"""The art direction of a universe: `universes.style` (docs/plan.md 17.5, L2-06).

`style` holds the frame `format`, the episode length `episode_s`, the written `guide` and the
official style images `anchors`. A style exploration makes candidates; `StyleService.adopt`
is the person's decision, by hand only: an agent may describe a style, never set it. Every
new image of the Lab then follows the first anchor (`references.style_references`), and
Claude's art director reads the guide.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound

STYLE_ANCHORS_MAX = 3
STYLE_GUIDE_MAX = 4000


@dataclass(frozen=True, slots=True)
class StyleAnchor:
    asset_id: UUID
    sha256: str
    width: int | None = None
    height: int | None = None


def style_anchors(style: Mapping[str, Any]) -> list[StyleAnchor]:
    """The style images of `universes.style`, in the person's order; unreadable ones skipped."""
    found = []
    for raw in style.get("anchors") or ():
        try:
            found.append(
                StyleAnchor(
                    asset_id=UUID(str(raw["asset_id"])),
                    sha256=str(raw["sha256"]),
                    width=raw.get("width"),
                    height=raw.get("height"),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return found


def style_guide(style: Mapping[str, Any]) -> str:
    guide = style.get("guide")
    return guide.strip() if isinstance(guide, str) else ""


def universe_format(style: Mapping[str, Any]) -> tuple[str, int]:
    """The frame and the length its episodes have, unless one says otherwise."""
    aspect, seconds = style.get("format"), style.get("episode_s")
    return (
        str(aspect) if aspect in ("9:16", "16:9", "1:1") else "9:16",
        max(15, min(90, int(seconds))) if isinstance(seconds, int | float) else 45,
    )


def style_facts(style: Mapping[str, Any]) -> dict[str, Any]:
    """The style as Claude reads it: words and numbers, the images only counted."""
    facts = {k: v for k, v in sorted(style.items()) if v and k != "anchors"}
    if anchors := style_anchors(style):
        facts["official style images"] = (
            f"{len(anchors)}, the first one is sent with every new image: never describe another "
            "art style in a prompt"
        )
    return facts


class StyleService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def adopt(
        self,
        universe_id: UUID,
        *,
        anchors: Sequence[UUID] | None = None,
        guide: str | None = None,
    ) -> models.Universe:
        """Set the style images (their order counts: the first follows every new image) and
        the guide; what is not given stays, as do the format and the episode length."""
        universe = await self.session.get(models.Universe, universe_id, with_for_update=True)
        if universe is None:
            raise NotFound(f"universe {universe_id} not found")
        style = dict(universe.style)
        if anchors is not None:
            style["anchors"] = await self._anchors(anchors)
        if guide is not None:
            style["guide"] = guide.strip()
        universe.style = {k: v for k, v in style.items() if v not in ("", [])}
        await self.session.flush()
        return universe

    async def _anchors(self, asset_ids: Sequence[UUID]) -> list[dict[str, Any]]:
        ids = list(dict.fromkeys(asset_ids))
        if len(ids) > STYLE_ANCHORS_MAX:
            raise InvalidInput(f"{STYLE_ANCHORS_MAX} style images at most", field="anchors")
        rows = {
            a.id: a
            for a in await self.session.scalars(
                select(models.Asset).where(models.Asset.id.in_(ids))
            )
        }
        found = []
        for asset_id in ids:
            asset = rows.get(asset_id)
            if asset is None:
                raise NotFound(f"asset {asset_id} not found")
            if asset.kind != "image":
                raise InvalidInput("a style image is an image", field="anchors")
            anchor = StyleAnchor(asset.id, asset.sha256, asset.width, asset.height)
            found.append({**asdict(anchor), "asset_id": str(asset.id)})
        return found
