"""What the storyboard already has: the image of each shot, the sound of each line (M5-07).

They are generations of the episode, marked on `generations.sheet`: `set` (storyboard, line),
`key` (what it was made from). A shot shows the image a person chose, else the last one made for
it; an image made from another key than the shot's of the moment is still shown, and said to be
of an older version.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.production.state import BuildState

STORYBOARD, LINE = "storyboard", "line"


@dataclass(frozen=True)
class Made:
    """A file, and the generation it comes from when it was made here."""

    asset: models.Asset
    key: str = ""
    generation_id: UUID | None = None
    chosen: bool = False  # by a person


async def marked(
    session: AsyncSession, episode_id: UUID, kind: str, *, statuses: Sequence[str] = ()
) -> list[models.Generation]:
    """The generations of a kind, newest first."""
    g = models.Generation
    stmt = (
        select(g)
        .where(g.episode_id == episode_id, g.sheet["set"].astext == kind)
        .order_by(g.created_at.desc(), g.id.desc())
    )
    if statuses:
        stmt = stmt.where(g.status.in_(statuses))
    return list(await session.scalars(stmt))


async def output_files(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, models.Asset]:
    """The first file of each generation that is not refused."""
    if not ids:
        return {}
    o, a = models.GenerationOutput, models.Asset
    rows = await session.execute(
        select(o.generation_id, a)
        .join(a, a.id == o.asset_id)
        .where(o.generation_id.in_(ids), o.state != "rejected")
        .order_by(o.index.desc())
    )
    return {row[0]: row[1] for row in rows}


async def key_images(
    session: AsyncSession,
    episode: models.Episode,
    wanted: Mapping[UUID, str],
    also: Mapping[UUID, frozenset[str]] | None = None,
) -> dict[UUID, Made]:
    """The image each shot shows. `wanted`: the shots, and the key they have now; `also`: the
    keys they have with the other models they were drawn with."""
    chosen = BuildState.read(episode).images
    picked = {shot: chosen[str(shot)] for shot in wanted if str(shot) in chosen}
    a = models.Asset
    assets = {
        row.id: row for row in await session.scalars(select(a).where(a.id.in_(picked.values())))
    }
    found = {
        shot: Made(assets[asset_id], key=wanted[shot], chosen=True)
        for shot, asset_id in picked.items()
        if asset_id in assets
    }
    done = await marked(session, episode.id, STORYBOARD, statuses=("completed",))
    files = await output_files(session, [g.id for g in done])
    for shot, key in wanted.items():
        if shot in found:
            continue
        for g in done:
            made_from = str((g.sheet or {}).get("key", ""))
            same = bool(made_from) and (made_from == key or made_from in (also or {}).get(shot, ()))
            if g.id in files and (g.shot_id == shot or same):
                found[shot] = Made(files[g.id], key=made_from, generation_id=g.id)
                break
    return found


async def spoken(session: AsyncSession, episode_id: UUID, keys: Sequence[str]) -> dict[str, Made]:
    """The sounds already made for these lines, by key: nothing said twice is paid twice."""
    done = await marked(session, episode_id, LINE, statuses=("completed",))
    files = await output_files(session, [g.id for g in done])
    found: dict[str, Made] = {}
    for g in done:
        key = str((g.sheet or {}).get("key", ""))
        if key in keys and key not in found and g.id in files:
            found[key] = Made(files[g.id], key=key, generation_id=g.id)
    return found


__all__ = ["LINE", "STORYBOARD", "Made", "key_images", "marked", "output_files", "spoken"]
