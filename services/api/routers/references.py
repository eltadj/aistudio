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
    PlannedReferenceOut,
    ReferenceLimitsOut,
    ReferencePlanIn,
    ReferencePlanOut,
    ReferenceProblemOut,
)
from studio_core.config import LabPresetsConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir.generation import ReferenceItem
from studio_core.ir.lab import SpecReference
from studio_core.lab.explorations import Brief, ExplorationService
from studio_core.lab.references import (
    Limits,
    load_mentioned,
    plan_lab_references,
    render_prompt,
    scopes_of,
    tags_by_asset,
    temporary_references,
)
from studio_core.mentions import resolve_prompt

router = APIRouter(tags=["references"], dependencies=[Depends(require_user)])

# Operators whose image source is the first input image (plan, section 10).
SOURCE_OPERATORS = frozenset({"edit", "variation", "upscale"})


def lab_presets(request: Request) -> LabPresetsConfig:
    presets: LabPresetsConfig = request.app.state.lab_presets
    return presets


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
    pinned ones; a complement by score; then the overrides. Nothing is written."""
    presets = lab_presets(request)
    await get_universe(session, body.universe_id)
    caps = backends.capabilities(body.backend_id)
    camera_id = body.camera_preset or presets.default_camera
    if camera_id not in presets.camera:
        raise InvalidInput(f"unknown camera preset {camera_id!r}", field="camera_preset")
    resolved = await resolve_prompt(session, body.universe_id, body.prompt_doc)
    entities = await load_mentioned(
        session, body.universe_id, resolved.prompt, assets=asset_service
    )

    temporary = await temporary_references(
        session, resolved.prompt.ref_asset_ids(), source="manual", reason="déposée dans le prompt"
    )
    if body.exploration_id is not None:
        exploration = await ExplorationService(session, ui).get(body.exploration_id)
        if exploration.universe_id != body.universe_id:
            raise NotFound(f"exploration {body.exploration_id} does not exist in this universe")
        pinned_items = [ReferenceItem.model_validate(r) for r in exploration.pinned_refs]
        scopes = await scopes_of(session, (i.asset_id for i in pinned_items))
        temporary += [
            SpecReference(item=i, source="pinned", scope=scopes[i.asset_id]) for i in pinned_items
        ]
        known = {i.asset_id for i in pinned_items}
        imported = [a for a in Brief.model_validate(exploration.brief).asset_ids if a not in known]
        temporary += await temporary_references(
            session, imported, source="pinned", reason="importée dans l’exploration"
        )

    added = [o.item for o in body.overrides if o.item is not None]
    scopes = await scopes_of(session, (i.asset_id for i in added))
    reserved = 1 if caps.kind == "image" and body.operator in SOURCE_OPERATORS else 0
    limits = Limits(
        images=max(0, caps.max_ref_images - reserved),
        videos=caps.max_ref_videos,
        audios=caps.max_ref_audios,
    )
    plan = plan_lab_references(
        entities,
        camera_id=camera_id,
        camera=presets.camera[camera_id],
        limits=limits,
        config=presets.references,
        outfits=body.outfits,
        temporary=temporary,
        overrides=body.overrides,
        scopes=scopes,
    )

    ids = [r.item.asset_id for r in plan.references]
    assets = {
        a.id: a for a in await session.scalars(select(models.Asset).where(models.Asset.id.in_(ids)))
    }
    for ref in plan.references:
        asset = assets.get(ref.item.asset_id)
        if asset is None:
            raise NotFound(f"asset {ref.item.asset_id} not found")
        if asset.sha256 != ref.item.sha256 or asset.kind != ref.item.media:
            raise InvalidInput(
                f"reference {ref.item.asset_id}: sha256 or media differs from the asset",
                field="overrides",
            )
    names = {e.ref.entity_id: e.name for e in entities}
    tags = tags_by_asset(plan.references)
    return ReferencePlanOut(
        prompt=render_prompt(resolved.prompt, plan.references, names),
        prompt_doc=resolved.prompt,
        references=[
            PlannedReferenceOut(
                reference=r,
                tag=tags[r.item.asset_id],
                asset=AssetOut.of(assets[r.item.asset_id]),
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
        camera_preset=camera_id,
        planner_version=plan.planner_version,
    )
