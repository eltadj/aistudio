"""The wardrobe of a character (L2-02): every outfit made for them or approved in their
capsule, with where it stands: in progress in the Lab, waiting for a decision, or in the
story from an episode on."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.db import models
from studio_core.errors import NotFound
from studio_core.lab.manifests import read_manifest
from studio_core.ledger.projections import Projector


@dataclass(frozen=True)
class Look:
    """One outfit. `slug` names it in the capsule; `None` fields: not known or not yet."""

    slug: str
    name: str
    entity: models.Entity | None
    exploration_id: UUID | None
    asset_id: UUID | None  # the image that shows it
    images: int  # approved references of the wearer in it
    version: int | None  # the capsule version that brought it
    since: int | None  # the story time of that version
    worn: bool  # what the wearer has on at the end of the story so far


async def wearer_of(session: AsyncSession, outfit: models.Entity) -> models.Entity | None:
    """Who an outfit was made for, from the brief of its exploration."""
    if outfit.kind != "outfit":
        return None
    x = models.Exploration
    wearer_id = await session.scalar(
        select(x.brief["wearer_id"].astext)
        .where(x.entity_id == outfit.id, x.brief["wearer_id"].astext.is_not(None))
        .order_by(x.updated_at.desc())
        .limit(1)
    )
    return None if wearer_id is None else await session.get(models.Entity, UUID(wearer_id))


async def wardrobe(session: AsyncSession, assets: AssetService, entity_id: UUID) -> list[Look]:
    wearer = await session.get(models.Entity, entity_id)
    if wearer is None:
        raise NotFound(f"entity {entity_id} not found", entity_id=str(entity_id))
    x, e, ci, a = models.Exploration, models.Entity, models.CapsuleItem, models.Asset
    made: dict[str, tuple[models.Entity, UUID | None]] = {}
    rows = await session.execute(
        select(e, x.id)
        .join(x, x.entity_id == e.id)
        .where(
            x.brief["wearer_id"].astext == str(entity_id),
            e.kind == "outfit",
            e.lifecycle != "archived",
        )
        .order_by(x.created_at)
    )
    for outfit, exploration_id in rows:
        made[outfit.slug] = (outfit, exploration_id)
    items: dict[str, list[models.CapsuleItem]] = {}
    for item in await session.scalars(
        select(ci)
        .join(a, a.id == ci.asset_id)
        .where(
            ci.entity_id == entity_id,
            ci.status == "approved",
            ci.outfit_slug.is_not(None),
            a.kind == "image",
        )
        .order_by(ci.role == "detail", ci.created_at, ci.id)
    ):
        items.setdefault(str(item.outfit_slug), []).append(item)
    unknown = [slug for slug in items if slug not in made]
    if unknown:
        for outfit in await session.scalars(
            select(e).where(
                e.universe_id == wearer.universe_id,
                e.kind == "outfit",
                e.slug.in_(unknown),
                e.lifecycle != "archived",
            )
        ):
            made[outfit.slug] = (outfit, None)

    since = await _first_versions(session, assets, wearer)
    worn = None
    if wearer.lifecycle in ("canonical", "approved"):
        worn = (await Projector(session).entity_state(wearer.universe_id, wearer.id)).outfit
    looks = []
    for slug in [*made, *(s for s in items if s not in made)]:
        entity, started = made.get(slug, (None, None))
        shown = items.get(slug, [])
        asset_id = shown[0].asset_id if shown else None
        if asset_id is None and entity is not None:
            asset_id = await _own_image(session, entity.id)
        first = next(
            ((v, pos) for v, pos, ids in since if any(i.asset_id in ids for i in shown)), None
        )
        looks.append(
            Look(
                slug=slug,
                name=entity.name if entity is not None else slug,
                entity=entity,
                exploration_id=started,
                asset_id=asset_id,
                images=len(shown),
                version=first[0] if first else None,
                since=first[1] if first else None,
                worn=worn == slug,
            )
        )
    return looks


async def _own_image(session: AsyncSession, outfit_id: UUID) -> UUID | None:
    """An outfit not given to its wearer yet: its own first approved image."""
    ci = models.CapsuleItem
    found: UUID | None = await session.scalar(
        select(ci.asset_id)
        .where(ci.entity_id == outfit_id, ci.status == "approved", ci.role != "voice")
        .order_by(ci.is_anchor.desc(), ci.created_at, ci.id)
        .limit(1)
    )
    return found


async def _first_versions(
    session: AsyncSession, assets: AssetService, wearer: models.Entity
) -> list[tuple[int, int, set[UUID]]]:
    """The capsule versions published on main, oldest first: version, story time, images."""
    ev = models.Event
    rows = await session.execute(
        select(ev.payload, ev.story_pos)
        .where(
            ev.type == "CapsuleVersionPublished",
            ev.universe_id == wearer.universe_id,
            ev.subject_id == wearer.id,
            ev.branch == "main",
            ev.superseded_by.is_(None),
        )
        .order_by(ev.seq)
    )
    versions = []
    for payload, pos in rows:
        manifest = await read_manifest(assets, payload["manifest_sha256"])
        if manifest is None:
            continue
        versions.append((int(payload["version"]), pos, {i.asset_id for i in manifest.items}))
    return versions
