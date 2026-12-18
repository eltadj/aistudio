"""Entities: golden record, projected state at a story time, history (section 16)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import SessionDep, require_user
from services.api.pagination import (
    DEFAULT_LIMIT,
    CursorQuery,
    LimitQuery,
    Page,
    decode_cursor,
    encode_cursor,
)
from services.api.schemas import EntityOut, EventOut, GoldenRecordOut
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir.base import MAX_EPISODE, MAX_LEVEL, story_pos
from studio_core.ledger.projections import EntityState, Projector
from studio_core.ledger.store import MAIN, EventStore

router = APIRouter(tags=["entities"], dependencies=[Depends(require_user)])

Level = Annotated[int | None, Query(ge=0, le=MAX_LEVEL)]


async def get_entity(session: AsyncSession, entity_id: UUID) -> models.Entity:
    entity = await session.get(models.Entity, entity_id)
    if entity is None:
        raise NotFound(f"entity {entity_id} does not exist")
    return entity


def story_point(
    episode: int | None, scene: int | None, beat: int | None, shot: int | None
) -> int | None:
    """Story position of a query. Omitted inner levels mean the end of the enclosing one:
    `episode=12` is the state at the end of episode 12."""
    if episode is None:
        if any(v is not None for v in (scene, beat, shot)):
            raise InvalidInput("scene, beat and shot need an episode")
        return None
    if (beat is not None and scene is None) or (shot is not None and beat is None):
        raise InvalidInput("give scene before beat, and beat before shot")
    return story_pos(
        episode,
        MAX_LEVEL if scene is None else scene,
        MAX_LEVEL if beat is None else beat,
        MAX_LEVEL if shot is None else shot,
    )


@router.get("/entities/{entity_id}", response_model=GoldenRecordOut)
async def golden_record(
    entity_id: UUID, session: SessionDep, branch: str = MAIN
) -> GoldenRecordOut:
    entity = await get_entity(session, entity_id)
    state = await Projector(session).entity_state(entity.universe_id, entity_id, branch=branch)
    return GoldenRecordOut(entity=EntityOut.of(entity), branch=branch, state=state)


@router.get("/entities/{entity_id}/state", response_model=EntityState)
async def state_at(
    entity_id: UUID,
    session: SessionDep,
    episode: Annotated[int | None, Query(ge=0, le=MAX_EPISODE)] = None,
    scene: Level = None,
    beat: Level = None,
    shot: Level = None,
    branch: str = MAIN,
) -> EntityState:
    entity = await get_entity(session, entity_id)
    at = story_point(episode, scene, beat, shot)
    return await Projector(session).entity_state(
        entity.universe_id, entity_id, at=at, branch=branch
    )


@router.get("/entities/{entity_id}/history", response_model=Page[EventOut])
async def history(
    entity_id: UUID,
    session: SessionDep,
    branch: str = MAIN,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[EventOut]:
    """Events of the entity, most recent decision first."""
    entity = await get_entity(session, entity_id)
    before = decode_cursor(cursor, 1)
    events = await EventStore(session).read(
        entity.universe_id,
        branch,
        subject_id=entity_id,
        max_seq=int(before[0]) - 1 if before else None,
        order="seq_desc",
        limit=limit + 1,
    )
    items = [EventOut.of(e) for e in events[:limit]]
    return Page(
        items=items, next_cursor=encode_cursor(items[-1].seq) if len(events) > limit else None
    )
