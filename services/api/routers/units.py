"""The clips of an episode (docs/plan.md 11 and 16; ticket M4-04): what each one sends to its
model, and the person's changes to its references."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from services.api.deps import (
    AssetServiceDep,
    BackendsDep,
    BudgetGuardDep,
    GenerationServiceDep,
    SessionDep,
    UiConfigDep,
    require_user,
)
from services.api.production_schemas import ReferenceOverridesIn, UnitOut
from services.api.schemas import EstimateOut, ReferenceLimitsOut
from studio_core.db import models
from studio_core.production.compile import CompiledUnit, EpisodeCompiler

router = APIRouter(tags=["production"], dependencies=[Depends(require_user)])


def get_compiler(
    request: Request, session: SessionDep, assets: AssetServiceDep, backends: BackendsDep
) -> EpisodeCompiler:
    return EpisodeCompiler(
        session,
        assets=assets,
        backends=backends,
        lab=request.app.state.lab_presets.references,
        production=request.app.state.production_config,
    )


CompilerDep = Annotated[EpisodeCompiler, Depends(get_compiler)]


async def unit_out(
    compiled: CompiledUnit,
    session: SessionDep,
    backends: BackendsDep,
    generations: GenerationServiceDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> UnitOut:
    refs = [r.item for r in compiled.plan.references]
    a, e = models.Asset, models.Entity
    assets = {
        row.id: row
        for row in await session.scalars(select(a).where(a.id.in_([i.asset_id for i in refs])))
    }
    shown = {i.entity.entity_id for i in refs if i.entity}
    names = await session.execute(select(e.id, e.name).where(e.id.in_(shown)))
    estimate = None
    if not compiled.plan.blocking:
        priced = await generations.price(compiled.spec)
        estimate = EstimateOut.of(
            priced,
            await guard.estimate(
                priced.request,
                confirm_above_usd=ui.confirm_above_usd,
                scope="episode",
                episode_id=compiled.row.episode_id,
            ),
        )
    caps = backends.capabilities(compiled.row.backend_id)
    limits = ReferenceLimitsOut(
        images=caps.max_ref_images,
        videos=caps.max_ref_videos if caps.supports.reference_videos else 0,
        audios=caps.max_ref_audios,
    )
    return UnitOut.of(
        compiled, assets, {entity_id: name for entity_id, name in names}, limits, estimate
    )


@router.get("/generation-units/{unit_id}", response_model=UnitOut)
async def get_unit(
    unit_id: UUID,
    compiler: CompilerDep,
    session: SessionDep,
    backends: BackendsDep,
    generations: GenerationServiceDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> UnitOut:
    """A clip as it would be made now: its request on the canon of the moment, its price."""
    compiled = await compiler.compile_unit(unit_id)
    return await unit_out(compiled, session, backends, generations, guard, ui)


@router.put("/generation-units/{unit_id}/reference-overrides", response_model=UnitOut)
async def set_reference_overrides(
    unit_id: UUID,
    body: ReferenceOverridesIn,
    compiler: CompilerDep,
    session: SessionDep,
    backends: BackendsDep,
    generations: GenerationServiceDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> UnitOut:
    """Remove, replace, add or pin references of a clip. They are applied after the automatic
    choice and kept from one compilation to the next; only this clip has to be made again."""
    compiled = await compiler.set_overrides(unit_id, body.overrides)
    return await unit_out(compiled, session, backends, generations, guard, ui)
