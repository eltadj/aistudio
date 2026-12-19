"""Explorations (docs/plan.md 16, revision 2): where the Lab works, never canon."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from services.api.deps import SessionDep, UiConfigDep, UserDep, require_user
from services.api.idempotency import IdempotencyDep
from services.api.pagination import (
    DEFAULT_LIMIT,
    CursorQuery,
    LimitQuery,
    Page,
    decode_cursor,
    encode_cursor,
)
from services.api.schemas import (
    ExplorationIn,
    ExplorationKind,
    ExplorationOut,
    ExplorationPatch,
    ExplorationStatus,
)
from studio_core.lab.explorations import UNSET, ExplorationService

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
    idem: IdempotencyDep,
) -> JSONResponse:
    """Title, mode, brief, Autopilot envelope, pinned references, archiving. An archived
    exploration only accepts `status: active`."""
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
    )
    [summary] = await service.summaries([exploration])
    return await idem.respond(session, 200, ExplorationOut.of(summary))
