"""The clips of an episode (docs/plan.md 11 and 16; ticket M4-04): what each one sends to its
model, and the person's changes to its references."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import (
    BackendsDep,
    BudgetGuardDep,
    GenerationServiceDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    require_user,
)
from services.api.production_schemas import ReferenceOverridesIn, UnitOut, references_of
from services.api.schemas import EstimateOut, PlannedReferenceOut, ReferenceLimitsOut
from services.api.studio import StudioDep, nudge
from studio_core.compiler.references import UnitReferencePlan
from studio_core.db import models
from studio_core.production.compile import CompiledUnit, EpisodeCompiler

router = APIRouter(tags=["production"], dependencies=[Depends(require_user)])


def get_compiler(session: SessionDep, deps: StudioDep) -> EpisodeCompiler:
    return deps.compiler(session)


CompilerDep = Annotated[EpisodeCompiler, Depends(get_compiler)]


async def planned_out(session: AsyncSession, plan: UnitReferencePlan) -> list[PlannedReferenceOut]:
    """The references of a plan, with their files and the names of who they show."""
    refs = [r.item for r in plan.references]
    a, e = models.Asset, models.Entity
    assets = {
        row.id: row
        for row in await session.scalars(select(a).where(a.id.in_([i.asset_id for i in refs])))
    }
    shown = {i.entity.entity_id for i in refs if i.entity}
    names = await session.execute(select(e.id, e.name).where(e.id.in_(shown)))
    return references_of(plan, assets, {entity_id: name for entity_id, name in names})


async def unit_out(
    compiled: CompiledUnit,
    session: SessionDep,
    backends: BackendsDep,
    generations: GenerationServiceDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> UnitOut:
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
    references = await planned_out(session, compiled.plan)
    return UnitOut.of(compiled, references, limits, estimate)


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
    launcher: LauncherDep,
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
    episode = await session.get_one(models.Episode, compiled.row.episode_id)
    await nudge(session, launcher, episode)
    return await unit_out(compiled, session, backends, generations, guard, ui)
