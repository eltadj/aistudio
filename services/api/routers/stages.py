"""The stage of a place (docs/plan.md 16 and 17.12; tickets M9-01, M9-02, ADR 0018).

A grey model in metres, marks and cameras. It is a working plan: nothing here writes the canon,
and nothing here costs anything. The browser draws what a camera sees; a person gives that view
to a shot."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends

from services.api.deps import HumanDep, LauncherDep, SessionDep, require_user
from services.api.stage_schemas import PlateIn, StageViewOut
from services.api.studio import StudioDep, nudge
from studio_core.production.staging import Staging
from studio_core.stages.model import StageContent

router = APIRouter(tags=["stages"], dependencies=[Depends(require_user)])


@router.get("/entities/{entity_id}/stage", response_model=StageViewOut)
async def read_place_stage(entity_id: UUID, session: SessionDep, deps: StudioDep) -> StageViewOut:
    """The stage of a place, None while nobody has built it, and the shots filmed there."""
    return StageViewOut.of(await Staging(session, deps).view(entity_id))


@router.post("/entities/{entity_id}/stage", response_model=StageViewOut)
async def create_stage(
    entity_id: UUID, session: SessionDep, deps: StudioDep, user: HumanDep
) -> StageViewOut:
    """An empty room; the stage the place already has if it has one."""
    return StageViewOut.of(await Staging(session, deps).create(entity_id))


@router.get("/stages/{stage_id}", response_model=StageViewOut)
async def read_stage(stage_id: UUID, session: SessionDep, deps: StudioDep) -> StageViewOut:
    return StageViewOut.of(await Staging(session, deps).of_stage(stage_id))


@router.put("/stages/{stage_id}", response_model=StageViewOut)
async def save_stage(
    stage_id: UUID, body: StageContent, session: SessionDep, deps: StudioDep, user: HumanDep
) -> StageViewOut:
    """The scenery, the marks and the cameras, whole. The view already given to a shot stays
    with its camera, whatever is sent for it; a camera left out takes its view away."""
    return StageViewOut.of(await Staging(session, deps).save(stage_id, body))


@router.post("/stages/{stage_id}/plates", response_model=StageViewOut)
async def give_view(
    stage_id: UUID,
    body: PlateIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> StageViewOut:
    """The view of a camera becomes the composition of its shot: its key image is drawn on it,
    and the shot takes the camera's lens, height and framing. Its image is to be made again."""
    staging = Staging(session, deps)
    view = await staging.give_view(stage_id, body.camera_id, body.asset_id)
    shown = next(s for s in view.shots if s.camera and s.camera.id == body.camera_id)
    await nudge(session, launcher, shown.found.episode)
    return StageViewOut.of(view)
