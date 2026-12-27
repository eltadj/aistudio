"""A spec's assets, with URLs a provider can fetch (docs/plan.md, sections 9 and 10).

The spec names assets by id and sha256, never by URL: URLs are presigned here, just before a
request is built, and expire. A reference whose bytes changed, or of the wrong media, is
refused before anything is sent.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.errors import InvalidInput
from studio_core.ir.lab import GenerationSpec
from studio_core.providers.base import (
    ModelCapabilities,
    ResolvedImage,
    ResolvedReference,
    ResolvedReferences,
    ResolvedSource,
    ResolvedVideo,
    input_frame,
)


async def _assets(session: AsyncSession, ids: set[UUID]) -> dict[UUID, models.Asset]:
    if not ids:
        return {}
    rows = await session.scalars(select(models.Asset).where(models.Asset.id.in_(ids)))
    found = {a.id: a for a in rows}
    missing = sorted(str(i) for i in ids - found.keys())
    if missing:
        raise InvalidInput(f"unknown asset(s): {', '.join(missing)}", assets=missing)
    return found


def _image(asset: models.Asset, url: str, what: str) -> ResolvedImage:
    if asset.kind != "image" or not asset.width or not asset.height:
        raise InvalidInput(f"{what} {asset.id} is not a probed image", asset_id=str(asset.id))
    return ResolvedImage(
        asset_id=asset.id, sha256=asset.sha256, url=url, width=asset.width, height=asset.height
    )


def _source(asset: models.Asset, url: str) -> ResolvedSource:
    if asset.kind == "video":
        if not (asset.width and asset.height and asset.duration_ms and asset.fps):
            raise InvalidInput(f"source {asset.id} is not a probed video", asset_id=str(asset.id))
        return ResolvedVideo(
            asset_id=asset.id,
            sha256=asset.sha256,
            url=url,
            duration_s=asset.duration_ms / 1000,
            width=asset.width,
            height=asset.height,
            fps=float(asset.fps),
        )
    return _image(asset, url, "source")


def cut_to(caps: ModelCapabilities, video: ResolvedVideo) -> tuple[int, int] | None:
    """The frame of the model a clip must be cut to before it is sent, its pace with it; None when
    it goes as it is, or when the model would refuse it anyway (`build` says why)."""
    frame = input_frame(caps, video.width, video.height)
    paced = caps.fps is None or abs(video.fps - caps.fps) <= 0.01
    if frame is None or caps.input_gap is None:
        return None
    return None if paced and frame == (video.width, video.height) else frame


def as_sent(
    caps: ModelCapabilities, refs: ResolvedReferences, url: str | None = None
) -> ResolvedReferences:
    """The clip to change or to carry on in the frame of the model that receives it: another model
    may have made it (ADR 0024). `url`: where the clip that was cut is; None, before the launch:
    the request is only priced."""
    video = refs.source
    if not isinstance(video, ResolvedVideo) or (frame := cut_to(caps, video)) is None:
        return refs
    sent = {"width": frame[0], "height": frame[1], "fps": float(caps.fps or video.fps)}
    return refs.model_copy(
        update={"source": video.model_copy(update={**sent, "url": url or video.url})}
    )


async def resolve_references(
    session: AsyncSession, store: ObjectStore, spec: GenerationSpec, *, ttl_s: int
) -> ResolvedReferences:
    """The spec's references (same order), source and mask, each with a presigned URL."""
    mask_id = spec.region.mask_asset_id if spec.region is not None else None
    ids = {r.item.asset_id for r in spec.references}
    ids |= {i for i in (spec.source_asset_id, mask_id) if i is not None}
    assets = await _assets(session, ids)

    async def url(asset: models.Asset) -> str:
        return await store.presign_get(asset.storage_key, ttl_s=ttl_s)

    items = []
    for position, ref in enumerate(spec.references):
        asset = assets[ref.item.asset_id]
        if asset.sha256 != ref.item.sha256:
            raise InvalidInput(
                f"reference {position + 1}: asset {asset.id} is not the bytes the spec names",
                asset_id=str(asset.id),
            )
        if asset.kind != ref.item.media:
            raise InvalidInput(
                f"reference {position + 1}: asset {asset.id} is {asset.kind}, not {ref.item.media}",
                asset_id=str(asset.id),
            )
        seconds = asset.duration_ms / 1000 if asset.duration_ms else None
        items.append(ResolvedReference(item=ref.item, url=await url(asset), duration_s=seconds))
    source = None
    if spec.source_asset_id is not None:
        asset = assets[spec.source_asset_id]
        source = _source(asset, await url(asset))
    mask = None
    if mask_id is not None:
        asset = assets[mask_id]
        mask = _image(asset, await url(asset), "mask")
        if source is not None and (mask.width, mask.height) != (source.width, source.height):
            raise InvalidInput(
                f"the mask is {mask.width}x{mask.height}, its source "
                f"{source.width}x{source.height}: they must have the same size",
                field="spec_draft.region.mask_asset_id",
            )
    return ResolvedReferences(items=items, source=source, mask=mask)
