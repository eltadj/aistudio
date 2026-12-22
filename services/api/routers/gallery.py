"""The gallery of a universe (S11, docs/plan.md 17.5; L2-11): every output, its filters, the
filters kept under a name, and « Plus comme celle-ci »."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from services.api.deps import (
    AssetServiceDep,
    BudgetGuardDep,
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
    decode_cursor,
    encode_cursor,
)
from services.api.routers.generations import outputs_out
from services.api.schemas import (
    CapUsageOut,
    GalleryItemOut,
    GalleryModelOut,
    GalleryPageOut,
    GalleryUse,
    OutputState,
    SavedFilterIn,
    SavedFilterOut,
    SavedFiltersOut,
    SimilarEstimateOut,
    SimilarIn,
    SimilarOut,
)
from studio_core.lab.gallery import GalleryItem, GalleryQuery, GalleryService

router = APIRouter(tags=["gallery"], dependencies=[Depends(require_user)])


def get_gallery(
    request: Request,
    session: SessionDep,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
) -> GalleryService:
    return GalleryService(
        session,
        store=assets.store,
        config=ui.gallery,
        embedder=request.app.state.embedder,
        budget=budget,
        confirm_above_usd=ui.confirm_above_usd,
    )


GalleryDep = Annotated[GalleryService, Depends(get_gallery)]


async def _items_out(session: SessionDep, items: Sequence[GalleryItem]) -> list[GalleryItemOut]:
    outputs = await outputs_out(session, [i.output for i in items])
    return [GalleryItemOut.of(i, out) for i, out in zip(items, outputs, strict=True)]


@router.get("/universes/{universe_id}/gallery", response_model=GalleryPageOut)
async def list_gallery(
    universe_id: UUID,
    session: SessionDep,
    gallery: GalleryDep,
    entity_id: Annotated[
        list[UUID] | None, Query(description="Mentioned or made: every one of them")
    ] = None,
    media: Annotated[list[Literal["image", "video", "audio"]] | None, Query()] = None,
    state: Annotated[list[OutputState] | None, Query(description="Default: new and kept")] = None,
    backend_id: Annotated[list[str] | None, Query()] = None,
    use: Annotated[list[GalleryUse] | None, Query()] = None,
    cost_min: Annotated[Decimal | None, Query(ge=0)] = None,
    cost_max: Annotated[Decimal | None, Query(ge=0)] = None,
    since: datetime | None = None,
    until: Annotated[datetime | None, Query(description="Excluded")] = None,
    q: Annotated[str, Query(max_length=200)] = "",
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> GalleryPageOut:
    """Every output of the universe, most recent first."""
    query = GalleryQuery(
        universe_id=universe_id,
        entity_ids=entity_id or (),
        media=media or (),
        states=state or (),
        backend_ids=backend_id or (),
        use=use or (),
        cost_min=cost_min,
        cost_max=cost_max,
        since=since,
        until=until,
        text=q,
    )
    after = decode_cursor(cursor, 2)
    found = await gallery.page(
        query,
        after=(datetime.fromisoformat(after[0]), UUID(after[1])) if after else None,
        limit=limit,
    )
    page = found[:limit]
    last = page[-1].output if page and len(found) > limit else None
    first = cursor is None
    return GalleryPageOut(
        items=await _items_out(session, page),
        next_cursor=encode_cursor(last.created_at.isoformat(), last.id) if last else None,
        total=await gallery.total(query) if first else None,
        models=[
            GalleryModelOut(backend_id=b, count=n)
            for b, n in await gallery.models_used(universe_id)
        ]
        if first
        else None,
    )


@router.post("/gallery/similar/estimate", response_model=SimilarEstimateOut)
async def estimate_similar(
    body: SimilarIn, session: SessionDep, gallery: GalleryDep
) -> SimilarEstimateOut:
    """How « Plus comme celle-ci » would compare, and what it would pay. Nothing is written."""
    source, plan, estimate = await gallery.estimate(body.output_id)
    [shown] = await _items_out(session, [source])
    return SimilarEstimateOut(
        method=plan.method,
        source=shown,
        to_read=len(plan.todo),
        estimated_usd=float(estimate.usd),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if estimate.blocking is None else estimate.blocking.scope,
        requires_confirmation=estimate.requires_confirmation,
    )


@router.post("/gallery/similar", response_model=SimilarOut)
async def similar(body: SimilarIn, session: SessionDep, gallery: GalleryDep) -> SimilarOut:
    """The outputs of the same universe most like this one, closest first."""
    found = await gallery.similar(body.output_id, confirm_usd=body.confirm_usd)
    return SimilarOut(
        method=found.method,
        items=await _items_out(session, found.items),
        cost_usd=float(found.cost_usd),
    )


@router.get("/universes/{universe_id}/saved-filters", response_model=SavedFiltersOut)
async def list_saved(universe_id: UUID, gallery: GalleryDep) -> SavedFiltersOut:
    return SavedFiltersOut(items=[SavedFilterOut.of(r) for r in await gallery.saved(universe_id)])


@router.post(
    "/universes/{universe_id}/saved-filters",
    status_code=201,
    response_model=SavedFilterOut,
    responses={409: {"description": "The name is taken"}},
)
async def save_filter(
    universe_id: UUID,
    body: SavedFilterIn,
    session: SessionDep,
    gallery: GalleryDep,
    user: UserDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    if (replay := await idem.replay(session)) is not None:
        return replay
    row = await gallery.save(
        universe_id,
        name=body.name,
        filters=body.filters.model_dump(mode="json", exclude_defaults=True),
        created_by=user,
    )
    return await idem.respond(session, 201, SavedFilterOut.of(row))


@router.delete("/saved-filters/{filter_id}", status_code=204)
async def forget_filter(filter_id: UUID, gallery: GalleryDep) -> Response:
    await gallery.forget(filter_id)
    return Response(status_code=204)
