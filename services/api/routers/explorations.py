"""Explorations (docs/plan.md 16, revision 2): where the Lab works, never canon."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from services.api.deps import (
    ActorDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    UserDep,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.pagination import (
    DEFAULT_LIMIT,
    CursorQuery,
    LimitQuery,
    Page,
    decode_cursor,
    encode_cursor,
)
from services.api.routers.autopilot import AutopilotDep
from services.api.schemas import (
    CapsuleItemOut,
    ConceptIn,
    ConceptOut,
    ExplorationIn,
    ExplorationKind,
    ExplorationOut,
    ExplorationPatch,
    ExplorationStatus,
    GenerationOutputOut,
    VoiceChoiceIn,
    VoiceChoiceOut,
)
from studio_core.assets.capsules import Actor
from studio_core.db import models
from studio_core.errors import NotFound
from studio_core.lab.explorations import UNSET, ExplorationService
from studio_core.lab.journey import JourneyService
from studio_core.lab.orchestration import SET_MODE_SIGNAL, lab_autopilot_workflow_id

router = APIRouter(tags=["explorations"], dependencies=[Depends(require_user)])


@router.get("/universes/{universe_id}/explorations", response_model=Page[ExplorationOut])
async def list_explorations(
    universe_id: UUID,
    session: SessionDep,
    ui: UiConfigDep,
    kind: Annotated[list[ExplorationKind] | None, Query()] = None,
    status: Annotated[ExplorationStatus, Query()] = "active",
    entity_id: UUID | None = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[ExplorationOut]:
    """The explorations grid (S3): most recently worked on first, with their number of
    generations, cost and cover."""
    after = decode_cursor(cursor, 2)
    rows = await ExplorationService(session, ui).browse(
        universe_id,
        kinds=kind or (),
        status=status,
        entity_id=entity_id,
        after=(datetime.fromisoformat(after[0]), UUID(after[1])) if after else None,
        limit=limit,
    )
    items = [ExplorationOut.of(r) for r in rows[:limit]]
    last = items[-1] if items else None
    more = len(rows) > limit and last is not None
    return Page(
        items=items,
        next_cursor=encode_cursor(last.updated_at.isoformat(), last.id) if more and last else None,
    )


@router.post(
    "/universes/{universe_id}/explorations", status_code=201, response_model=ExplorationOut
)
async def create_exploration(
    universe_id: UUID,
    body: ExplorationIn,
    session: SessionDep,
    user: UserDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A new exploration. For a new character, location, prop or outfit (no `entity_id`),
    its draft entity is created with it (`entity_id` of the response)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    service = ExplorationService(session, ui)
    exploration = await service.create(
        universe_id,
        body.kind,
        created_by=user,
        title=body.title,
        entity_id=body.entity_id,
        mode=body.mode,
        brief=body.brief,
    )
    [summary] = await service.summaries([exploration])
    return await idem.respond(session, 201, ExplorationOut.of(summary))


@router.get("/explorations/{exploration_id}", response_model=ExplorationOut)
async def get_exploration(
    exploration_id: UUID, session: SessionDep, ui: UiConfigDep
) -> ExplorationOut:
    service = ExplorationService(session, ui)
    [summary] = await service.summaries([await service.get(exploration_id)])
    return ExplorationOut.of(summary)


@router.patch("/explorations/{exploration_id}", response_model=ExplorationOut)
async def update_exploration(
    exploration_id: UUID,
    body: ExplorationPatch,
    session: SessionDep,
    ui: UiConfigDep,
    autopilot: AutopilotDep,
    launcher: LauncherDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Title, mode, brief, Autopilot envelope, pinned references, archiving, journey step.
    An archived exploration only accepts `status: active`. Choosing another mode, or archiving
    it, takes the exploration back from the Autopilot: its run ends, what it made stays."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    given = body.model_fields_set
    service = ExplorationService(session, ui)
    exploration = await service.update(
        exploration_id,
        title=body.title,
        mode=body.mode,
        brief=body.brief,
        envelope=body.envelope if "envelope" in given else UNSET,
        pinned_refs=body.pinned_refs,
        status=body.status,
        step=body.step,
    )
    [summary] = await service.summaries([exploration])
    taken_back = None
    if body.mode not in (None, "autopilot") or body.status == "archived":
        run = await autopilot.latest(exploration_id)
        if run is not None and run.status in models.AUTOPILOT_OPEN:
            taken_back = await autopilot.close(run.id)
    response = await idem.respond(session, 200, ExplorationOut.of(summary))
    if taken_back is not None:
        await session.commit()
        await launcher.signal(
            lab_autopilot_workflow_id(taken_back.id), SET_MODE_SIGNAL, body.mode or "copilot"
        )
    return response


@router.post("/explorations/{exploration_id}/concept", response_model=ConceptOut)
async def choose_concept(
    exploration_id: UUID,
    body: ConceptIn,
    session: SessionDep,
    ui: UiConfigDep,
    user: UserDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """« Choisir ce concept » (step 6): the output is kept, becomes the draft's main image
    and a candidate reference of role anchor. A concept chosen earlier leaves the capsule."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    service = ExplorationService(session, ui)
    exploration = await service.get(exploration_id, lock=True)
    chosen = await JourneyService(session).choose_concept(
        exploration, body.output_id, actor=Actor("human", user)
    )
    await service.touch(exploration)
    await session.refresh(exploration)
    asset = await session.get(models.Asset, chosen.output.asset_id)
    if asset is None:  # pragma: no cover - the output points at it
        raise NotFound(f"asset {chosen.output.asset_id} not found")
    [summary] = await service.summaries([exploration])
    out = ConceptOut(
        exploration=ExplorationOut.of(summary),
        output=GenerationOutputOut.of(chosen.output, asset),
        capsule_item=CapsuleItemOut.of(chosen.item, asset),
    )
    return await idem.respond(session, 200, out)


@router.post("/explorations/{exploration_id}/voice", response_model=VoiceChoiceOut)
async def choose_voice(
    exploration_id: UUID,
    body: VoiceChoiceIn,
    session: SessionDep,
    ui: UiConfigDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """« Choisir cette voix » (step 11): the sound heard becomes the entity's voice (the
    exploration's, or `entity_id` in a voice exploration), an approved
    reference of role voice; the voice chosen before is retired. A person's decision: an agent
    token gets 403."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    service = ExplorationService(session, ui)
    exploration = await service.get(exploration_id, lock=True)
    chosen = await JourneyService(session).choose_voice(
        exploration, body.output_id, actor=actor, entity_id=body.entity_id
    )
    await service.touch(exploration)
    out = VoiceChoiceOut(
        output=GenerationOutputOut.of(chosen.output, chosen.asset),
        capsule_item=CapsuleItemOut.of(chosen.item, chosen.asset),
    )
    return await idem.respond(session, 200, out)
