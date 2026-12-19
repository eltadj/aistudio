"""Drafts (docs/plan.md 16, revision 2): the Lab's entities before the canon."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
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
    DraftIn,
    DraftOut,
    DraftPatch,
    EntityOut,
    ProfileIn,
    ProfileRevisionOut,
)
from studio_core.errors import InvalidInput
from studio_core.lab import UNSET, EntityDraftService

router = APIRouter(tags=["drafts"], dependencies=[Depends(require_user)])


@router.post("/universes/{universe_id}/drafts", status_code=201, response_model=DraftOut)
async def create_draft(
    universe_id: UUID,
    body: DraftIn,
    session: SessionDep,
    user: UserDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A draft entity: provisional slug, empty profile (revision 1)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    draft = await EntityDraftService(session).create(
        universe_id,
        body.kind,
        body.name or ui.drafts.default_name(body.kind),
        created_by=user,
    )
    out = DraftOut(entity=EntityOut.of(draft.entity), profile=ProfileRevisionOut.of(draft.profile))
    return await idem.respond(session, 201, out)


@router.patch("/entities/{entity_id}", response_model=EntityOut)
async def update_draft(
    entity_id: UUID, body: DraftPatch, session: SessionDep, idem: IdempotencyDep
) -> JSONResponse:
    """Name, slug, tags or main image of a draft (409 once it is proposed for the canon)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    fields = body.model_dump(exclude_unset=True)
    for field in ("name", "slug", "tags"):
        if field in fields and fields[field] is None:
            raise InvalidInput(f"{field} cannot be null")
    entity = await EntityDraftService(session).update(
        entity_id,
        name=body.name,
        slug=body.slug,
        tags=body.tags,
        thumbnail_asset_id=fields.get("thumbnail_asset_id", UNSET),
    )
    return await idem.respond(session, 200, EntityOut.of(entity))


@router.post("/entities/{entity_id}/archive", response_model=EntityOut)
async def archive_draft(entity_id: UUID, session: SessionDep, idem: IdempotencyDep) -> JSONResponse:
    """Abandon a draft; its slug is free again."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    entity = await EntityDraftService(session).archive(entity_id)
    return await idem.respond(session, 200, EntityOut.of(entity))


@router.get("/entities/{entity_id}/profile", response_model=Page[ProfileRevisionOut])
async def list_profiles(
    entity_id: UUID,
    session: SessionDep,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[ProfileRevisionOut]:
    """Profile revisions, latest first."""
    before = decode_cursor(cursor, 1)
    rows = await EntityDraftService(session).profiles(
        entity_id, before=int(before[0]) if before else None, limit=limit + 1
    )
    items = [ProfileRevisionOut.of(r) for r in rows[:limit]]
    more = len(rows) > limit
    return Page(items=items, next_cursor=encode_cursor(items[-1].revision) if more else None)


@router.post("/entities/{entity_id}/profile", status_code=201, response_model=ProfileRevisionOut)
async def add_profile(
    entity_id: UUID, body: ProfileIn, session: SessionDep, user: UserDep, idem: IdempotencyDep
) -> JSONResponse:
    """A new profile revision of a draft."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    row = await EntityDraftService(session).add_profile(
        entity_id, body.profile, source=f"human:{user}"
    )
    return await idem.respond(session, 201, ProfileRevisionOut.of(row))
