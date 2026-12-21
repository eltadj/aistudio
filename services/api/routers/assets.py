"""Assets: presigned upload, finalisation with SHA-256 check, presigned read (section 16).

    1. POST /assets/uploads                       {sha256, mime, bytes}
       → deduplicated asset, or a presigned PUT with the headers to send
    2. PUT <upload.url> with upload.headers       (straight to the bucket)
    3. POST /assets/uploads/{upload_id}/complete  → the asset

The same bytes always give the same asset.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, RedirectResponse

from services.api.deps import AssetServiceDep, SessionDep, require_user
from services.api.idempotency import IdempotencyDep
from services.api.schemas import AssetOut, AssetUrlOut, UploadCompletedOut, UploadIn, UploadOut

router = APIRouter(prefix="/assets", tags=["assets"], dependencies=[Depends(require_user)])


@router.post("/uploads", response_model=UploadOut)
async def begin_upload(
    body: UploadIn, assets: AssetServiceDep, session: SessionDep, idem: IdempotencyDep
) -> JSONResponse:
    if (replay := await idem.replay(session)) is not None:
        return replay
    ticket = await assets.begin_upload(
        sha256=body.sha256, mime=body.mime, size=body.bytes, kind=body.kind
    )
    return await idem.respond(session, 200, UploadOut.of(ticket))


@router.post("/uploads/{upload_id}/complete", response_model=UploadCompletedOut)
async def complete_upload(
    upload_id: UUID, assets: AssetServiceDep, session: SessionDep, idem: IdempotencyDep
) -> JSONResponse:
    if (replay := await idem.replay(session)) is not None:
        return replay
    stored = await assets.complete_upload(upload_id)
    out = UploadCompletedOut(deduplicated=not stored.created, asset=AssetOut.of(stored.asset))
    return await idem.respond(session, 200, out)


@router.get("/{asset_id}", response_model=AssetOut)
async def read_asset(asset_id: UUID, assets: AssetServiceDep) -> AssetOut:
    return AssetOut.of(await assets.get(asset_id))


@router.get("/{asset_id}/url", response_model=AssetUrlOut)
async def read_url(
    asset_id: UUID,
    assets: AssetServiceDep,
    ttl_s: Annotated[int | None, Query(gt=0, le=7 * 24 * 3600)] = None,
) -> AssetUrlOut:
    """Presigned GET, valid S3_PRESIGN_TTL_S seconds unless `ttl_s` is given."""
    url, expires_at = await assets.read_url(asset_id, ttl_s=ttl_s)
    return AssetUrlOut(url=url, expires_at=expires_at)


@router.get(
    "/{asset_id}/content",
    response_class=RedirectResponse,
    status_code=307,
    responses={307: {"description": "Redirect to a presigned GET of the bytes"}},
)
async def read_content(
    asset_id: UUID,
    assets: AssetServiceDep,
    download: Annotated[bool, Query(description="Saved as a file, not shown (ST-18)")] = False,
) -> RedirectResponse:
    """For `<img src>` and `<video src>`: redirects to a presigned URL of the bytes;
    `download=true` makes the browser save it, named after its kind and hash."""
    url, _ = await assets.read_url(asset_id, download=download)
    return RedirectResponse(url, status_code=307, headers={"Cache-Control": "private, max-age=300"})
