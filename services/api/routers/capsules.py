"""Identity capsules: list and add references, approve, mark anchors, retire (section 16).

Every decision taken through the API is a human one, recorded in `reviews`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import SessionDep, UserDep, require_user
from services.api.idempotency import IdempotencyDep
from services.api.pagination import (
    DEFAULT_LIMIT,
    CursorQuery,
    LimitQuery,
    Page,
    decode_cursor,
    encode_cursor,
)
from services.api.routers.entities import get_entity
from services.api.schemas import (
    CapsuleApproveIn,
    CapsuleItemIn,
    CapsuleItemOut,
    CapsuleRetireIn,
)
from studio_core.assets import Actor, CapsuleRole, CapsuleService, CapsuleStatus
from studio_core.db import models

router = APIRouter(tags=["capsules"], dependencies=[Depends(require_user)])


async def item_out(session: AsyncSession, item: models.CapsuleItem) -> CapsuleItemOut:
    asset = await session.get(models.Asset, item.asset_id)
    assert asset is not None  # foreign key
    return CapsuleItemOut.of(item, asset)


@router.get("/entities/{entity_id}/capsule", response_model=Page[CapsuleItemOut])
async def list_capsule(
    entity_id: UUID,
    session: SessionDep,
    status: Annotated[list[CapsuleStatus] | None, Query()] = None,
    role: CapsuleRole | None = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[CapsuleItemOut]:
    """Oldest first; candidates and approved items unless `status` says otherwise."""
    await get_entity(session, entity_id)
    ci = models.CapsuleItem
    stmt = (
        select(ci, models.Asset)
        .join(models.Asset, models.Asset.id == ci.asset_id)
        .where(ci.entity_id == entity_id, ci.status.in_(status or ["candidate", "approved"]))
        .order_by(ci.created_at, ci.id)
    )
    if role is not None:
        stmt = stmt.where(ci.role == role)
    if (after := decode_cursor(cursor, 2)) is not None:
        created, last_id = datetime.fromisoformat(after[0]), UUID(after[1])
        stmt = stmt.where(
            or_(ci.created_at > created, and_(ci.created_at == created, ci.id > last_id))
        )
    rows = (await session.execute(stmt.limit(limit + 1))).all()
    items = [CapsuleItemOut.of(item, asset) for item, asset in rows[:limit]]
    more = len(rows) > limit
    return Page(
        items=items,
        next_cursor=encode_cursor(items[-1].created_at.isoformat(), items[-1].id) if more else None,
    )


@router.post("/entities/{entity_id}/capsule", status_code=201, response_model=CapsuleItemOut)
async def add_reference(
    entity_id: UUID, body: CapsuleItemIn, session: SessionDep, user: UserDep, idem: IdempotencyDep
) -> JSONResponse:
    """Add a reference as `candidate`."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    item = await CapsuleService(session).add(
        entity_id,
        body.asset_id,
        role=body.role,
        actor=Actor("human", user),
        tags=body.tags,
        view_yaw=body.view_yaw,
        view_pitch=body.view_pitch,
        outfit_slug=body.outfit_slug,
    )
    return await idem.respond(session, 201, await item_out(session, item))


@router.get("/capsule-items/{item_id}", response_model=CapsuleItemOut)
async def read_item(item_id: UUID, session: SessionDep) -> CapsuleItemOut:
    return await item_out(session, await CapsuleService(session).get(item_id))


@router.post("/capsule-items/{item_id}/approve", response_model=CapsuleItemOut)
async def approve_item(
    item_id: UUID,
    body: CapsuleApproveIn,
    session: SessionDep,
    user: UserDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Approve a candidate; `anchor: true` also marks it as an anchor (or an approved item)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    item = await CapsuleService(session).approve(
        item_id, actor=Actor("human", user), anchor=body.anchor, note=body.note
    )
    return await idem.respond(session, 200, await item_out(session, item))


@router.post("/capsule-items/{item_id}/retire", response_model=CapsuleItemOut)
async def retire_item(
    item_id: UUID,
    body: CapsuleRetireIn,
    session: SessionDep,
    user: UserDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Take a reference out of the capsule for good (anchors included: this is a human)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    item = await CapsuleService(session).retire(
        item_id, actor=Actor("human", user), reason=body.reason
    )
    return await idem.respond(session, 200, await item_out(session, item))
