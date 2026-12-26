"""Images as Claude looks at them: large enough to tell a bare foot from a shoe, no larger."""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select

from studio_core.db import models
from studio_core.errors import StorageError, StudioError
from studio_core.logging import get_logger
from studio_core.providers.llm import LLMImage

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.looking")


async def pictures(deps: StudioDeps, ids: Sequence[UUID], *, side_px: int) -> dict[UUID, LLMImage]:
    """These images, each fitted in a square of `side_px`. One that cannot be read is left out:
    an image less, not a check less."""
    a = models.Asset
    async with deps.db.session() as s:
        rows = {r.id: r for r in await s.scalars(select(a).where(a.id.in_(set(ids))))}
    found: dict[UUID, LLMImage] = {}
    with tempfile.TemporaryDirectory(prefix="look-") as tmp:
        for n, asset_id in enumerate(dict.fromkeys(ids)):
            row = rows.get(asset_id)
            if row is None or row.kind != "image":
                continue
            try:
                found[asset_id] = await _one(deps, row, Path(tmp) / f"{n}", side_px)
            except (StorageError, StudioError) as exc:
                log.warning("image.unreadable", asset_id=str(asset_id), why=exc.detail)
    return found


async def _one(deps: StudioDeps, asset: models.Asset, at: Path, side_px: int) -> LLMImage:
    small = asset.width and asset.height and max(asset.width, asset.height) <= side_px
    if small or deps.media is None:
        data = await deps.store.get_bytes(asset.storage_key)
        return LLMImage(media_type=asset.mime, data=data)
    # `still` writes a PNG beside its image: the source keeps another name.
    source = at.with_name(f"{at.name}-source{Path(asset.storage_key).suffix}")
    await deps.store.download(asset.storage_key, source)
    image = await deps.media.still(source, at.with_suffix(".jpg"), at_s=0, side_px=side_px)
    return LLMImage(media_type="image/jpeg", data=await asyncio.to_thread(image.read_bytes))


__all__ = ["pictures"]
