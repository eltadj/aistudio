"""References of a Lab generation (docs/plan.md 11 and 16, revision 2; ticket L1-04).

`POST /references/plan` proposes the references of a prompt, each with its reason, before
anything is launched; the person removes, replaces, adds or pins, and sends the result in
`spec_draft.references` with the rendered prompt.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from services.api.deps import AssetServiceDep, BackendsDep, SessionDep, UiConfigDep, require_user
from services.api.routers.universes import get_universe
from services.api.schemas import (
    AssetOut,
    CameraPresetOut,
    OpeningOut,
    OutfitChoiceOut,
    PlannedReferenceOut,
    ReferenceLimitsOut,
    ReferencePlanIn,
    ReferencePlanOut,
    ReferenceProblemOut,
    WardrobeOut,
)
from studio_core.config import LabPresetsConfig
from studio_core.db import models
from studio_core.lab.planning import PromptPlan, plan_prompt
from studio_core.lab.references import tags_by_asset

router = APIRouter(tags=["references"], dependencies=[Depends(require_user)])


def lab_presets(request: Request) -> LabPresetsConfig:
    presets: LabPresetsConfig = request.app.state.lab_presets
    return presets


async def _wardrobes(
    session: SessionDep, body: ReferencePlanIn, planned: PromptPlan
) -> list[WardrobeOut]:
    slugs = {s for looks in planned.wardrobes.values() for s in looks if s is not None}
    if not slugs:
        return []
    e = models.Entity
    rows = await session.execute(
        select(e.slug, e.name).where(
            e.universe_id == body.universe_id, e.kind == "outfit", e.slug.in_(slugs)
        )
    )
    names = {slug: name for slug, name in rows}
    return [
        WardrobeOut(
            entity_id=entity_id,
            name=planned.names[entity_id],
            worn=body.outfits.get(entity_id) or looks[0],
            choices=[
                OutfitChoiceOut(
                    slug=slug, label="Tenue habituelle" if slug is None else names.get(slug, slug)
                )
                for slug in looks
            ],
        )
        for entity_id, looks in planned.wardrobes.items()
    ]


@router.get("/references/camera-presets", response_model=list[CameraPresetOut])
async def list_camera_presets(request: Request) -> list[CameraPresetOut]:
    """The camera presets the planner aims at, the default first."""
    presets = lab_presets(request)
    order = [presets.default_camera, *(k for k in presets.camera if k != presets.default_camera)]
    return [
        CameraPresetOut(id=k, label=presets.camera[k].label, yaw=presets.camera[k].yaw)
        for k in order
    ]


@router.post("/references/plan", response_model=ReferencePlanOut)
async def plan_references(
    body: ReferencePlanIn,
    request: Request,
    session: SessionDep,
    backends: BackendsDep,
    ui: UiConfigDep,
    asset_service: AssetServiceDep,
) -> ReferencePlanOut:
    """References proposed for a prompt (rules-1, Lab version): for each mentioned entity
    its anchor and the view closest to the camera preset, in its outfit (a canonical entity
    from the capsule version in force); the images of the prompt and the exploration's
    pinned ones; a complement by score; then the overrides. A new video that starts from an
    image is sent it alone (`opening`). Nothing is written."""
    await get_universe(session, body.universe_id)
    planned = await plan_prompt(
        session,
        assets=asset_service,
        presets=lab_presets(request),
        ui=ui,
        caps=backends.capabilities(body.backend_id),
        universe_id=body.universe_id,
        prompt_doc=body.prompt_doc,
        operator=body.operator,
        camera_preset=body.camera_preset,
        exploration_id=body.exploration_id,
        overrides=body.overrides,
        outfits=body.outfits,
        story_pos=None if body.at is None else body.at.pos,
        first_frame=body.first_frame,
        bring_references=body.bring_references,
    )
    opening = planned.opening
    plan, limits, names = planned.plan, planned.plan.limits, planned.names
    tags = tags_by_asset(plan.references)
    return ReferencePlanOut(
        prompt=planned.prompt,
        prompt_doc=planned.prompt_doc,
        references=[
            PlannedReferenceOut(
                reference=r,
                tag=tags[r.item.asset_id],
                asset=AssetOut.of(planned.assets[r.item.asset_id]),
                entity_name=names.get(r.item.entity.entity_id) if r.item.entity else None,
            )
            for r in plan.references
        ],
        problems=[
            ReferenceProblemOut(
                code=p.code, message=p.message, blocking=p.blocking, entity_id=p.entity_id
            )
            for p in plan.problems
        ],
        limits=ReferenceLimitsOut(images=limits.images, videos=limits.videos, audios=limits.audios),
        camera_preset=planned.camera_preset,
        planner_version=plan.planner_version,
        wardrobes=await _wardrobes(session, body, planned),
        opening=None
        if opening is None
        else OpeningOut(
            first_asset_id=opening.first,
            last_asset_id=opening.last,
            alone=opening.alone,
            left_out=list(opening.left_out),
        ),
    )
