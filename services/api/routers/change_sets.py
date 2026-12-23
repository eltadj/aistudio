"""Change sets: list, propose, approve, reject (section 16).

Proposals sent through the API are authored by the signed-in human: valid ones are applied at
once. `invalid` and `conflicted` are ordinary outcomes, returned with their report.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import and_, or_, select

from services.api.canon_schemas import CanonChangeOut, CanonDiffOut
from services.api.deps import ActorDep, HumanDep, LinterDep, SessionDep, require_user
from services.api.idempotency import IdempotencyDep
from services.api.pagination import (
    DEFAULT_LIMIT,
    CursorQuery,
    LimitQuery,
    Page,
    decode_cursor,
    encode_cursor,
)
from services.api.routers.universes import get_universe
from services.api.schemas import (
    ApproveIn,
    ChangeSetIn,
    ChangeSetOut,
    ChangeSetStatus,
    LibraryEntityOut,
    RejectIn,
)
from studio_core.db import models
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.diff import changes_of
from studio_core.library import entity_cards

router = APIRouter(tags=["change-sets"], dependencies=[Depends(require_user)])


@router.get("/change-sets", response_model=Page[ChangeSetOut])
async def list_change_sets(
    session: SessionDep,
    universe_id: UUID,
    status: Annotated[list[ChangeSetStatus] | None, Query()] = None,
    branch: str | None = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[ChangeSetOut]:
    """Most recent first."""
    await get_universe(session, universe_id)
    cs = models.ChangeSet
    stmt = (
        select(cs).where(cs.universe_id == universe_id).order_by(cs.created_at.desc(), cs.id.desc())
    )
    if status:
        stmt = stmt.where(cs.status.in_(status))
    if branch is not None:
        stmt = stmt.where(cs.branch == branch)
    if (after := decode_cursor(cursor, 2)) is not None:
        created, last_id = datetime.fromisoformat(after[0]), UUID(after[1])
        stmt = stmt.where(
            or_(cs.created_at < created, and_(cs.created_at == created, cs.id < last_id))
        )
    rows = list((await session.execute(stmt.limit(limit + 1))).scalars())
    items = [ChangeSetOut.of(r) for r in rows[:limit]]
    more = len(rows) > limit
    return Page(
        items=items,
        next_cursor=encode_cursor(items[-1].created_at.isoformat(), items[-1].id) if more else None,
    )


@router.post("/change-sets", status_code=201, response_model=ChangeSetOut)
async def propose(
    body: ChangeSetIn, session: SessionDep, actor: ActorDep, linter: LinterDep, idem: IdempotencyDep
) -> JSONResponse:
    if (replay := await idem.replay(session)) is not None:
        return replay
    await get_universe(session, body.universe_id)
    cs = await ChangeSetService(session, linter).propose(
        body.universe_id,
        body.branch,
        body.ops,
        author_kind="human" if actor.is_human else "agent",
        author=actor.reviewer,
        summary=body.summary,
        base_seq=body.base_seq,
    )
    await session.refresh(cs)
    return await idem.respond(session, 201, ChangeSetOut.of(cs))


@router.get("/change-sets/{change_set_id}", response_model=ChangeSetOut)
async def read(change_set_id: UUID, session: SessionDep) -> ChangeSetOut:
    return ChangeSetOut.of(await ChangeSetService(session).get(change_set_id))


@router.get("/change-sets/{change_set_id}/diff", response_model=CanonDiffOut)
async def read_diff(change_set_id: UUID, session: SessionDep) -> CanonDiffOut:
    """What it changes in the canon: each event it proposes, beside what was true until then."""
    found = await changes_of(session, await ChangeSetService(session).get(change_set_id))
    cards = await entity_cards(session, found.entities)
    return CanonDiffOut(
        changes=[CanonChangeOut.of(c) for c in found.changes],
        entities=[LibraryEntityOut.card(c) for c in cards.values()],
        facts=found.facts,
    )


@router.post("/change-sets/{change_set_id}/approve", response_model=ChangeSetOut)
async def approve(
    change_set_id: UUID,
    session: SessionDep,
    user: HumanDep,
    idem: IdempotencyDep,
    body: ApproveIn | None = None,
) -> JSONResponse:
    """A person's approval (403 for an agent); the change set is applied at once (or becomes
    `conflicted`)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    cs = await ChangeSetService(session).approve(
        change_set_id, reviewer=user, note=body.note if body else None
    )
    return await idem.respond(session, 200, ChangeSetOut.of(cs))


@router.post("/change-sets/{change_set_id}/reject", response_model=ChangeSetOut)
async def reject(
    change_set_id: UUID, body: RejectIn, session: SessionDep, user: HumanDep, idem: IdempotencyDep
) -> JSONResponse:
    if (replay := await idem.replay(session)) is not None:
        return replay
    cs = await ChangeSetService(session).reject(change_set_id, reviewer=user, reason=body.reason)
    return await idem.respond(session, 200, ChangeSetOut.of(cs))
