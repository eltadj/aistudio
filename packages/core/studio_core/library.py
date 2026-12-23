"""Library (docs/plan.md 17.5, screen S8, ticket U1-07).

The library shows a universe's entities as cards: the main image, the lifecycle badge, a few
tags and how many references back the entity. `library` filters them by kind, lifecycle,
tags and a search text, and counts what each filter would leave (facets), so the screen can
show "Personnages 3" before it is clicked.

The lifecycle is the entity's own (`entities.lifecycle`, L1-01). Its main image is the one
set on the entity, else that of its first approved reference (anchors first); its tags are
its own, then those of its approved references, most used first.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.ledger.store import MAIN
from studio_core.text_search import SIMILAR, fold, match_rank

LIFECYCLES = models.LIFECYCLES
OFF_BRANCH = (*models.NOT_IN_CANON, "archived")
# Unticked lifecycle filters of S8 (docs/plan.md 17.5): shown only when asked for.
HIDDEN_BY_DEFAULT = ("draft", "archived")
# Rank of a search text found in the summary or the tags, after every match on the name.
DESCRIBED = SIMILAR + 1


@dataclass(frozen=True, slots=True)
class CapsuleSummary:
    """What an entity's capsule says about it on a card."""

    thumbnail_asset_id: UUID | None = None
    # The full image behind the thumbnail: what the viewer opens, downloads and edits (L2-03).
    image_asset_id: UUID | None = None
    # Size of the reference the thumbnail shows (a derived thumbnail keeps its ratio).
    thumbnail_width: int | None = None
    thumbnail_height: int | None = None
    tags: tuple[str, ...] = ()
    references: int = 0  # approved references
    anchors: int = 0
    candidates: int = 0  # references waiting for a decision
    # Latest capsule version published on main (canonical entities only).
    capsule_version: int | None = None


async def capsule_summaries(
    session: AsyncSession, entity_ids: Sequence[UUID]
) -> dict[UUID, CapsuleSummary]:
    """Summary of each entity's capsule; an entity without references is left out."""
    if not entity_ids:
        return {}
    ci = models.CapsuleItem
    rows = await session.execute(
        select(ci, models.Asset)
        .join(models.Asset, models.Asset.id == ci.asset_id)
        .where(ci.entity_id.in_(entity_ids), ci.status.in_(("approved", "candidate")))
        .order_by(ci.entity_id, ci.is_anchor.desc(), ci.created_at, ci.id)
    )
    by_entity: dict[UUID, list[tuple[models.CapsuleItem, models.Asset]]] = {}
    for item, asset in rows.all():
        by_entity.setdefault(item.entity_id, []).append((item, asset))
    return {entity_id: _summary(items) for entity_id, items in by_entity.items()}


async def capsule_versions(
    session: AsyncSession, entity_ids: Sequence[UUID], branch: str = MAIN
) -> dict[UUID, int]:
    """Latest capsule version published on the branch, by entity (none: left out)."""
    if not entity_ids:
        return {}
    e = models.Event
    rows = await session.execute(
        select(e.subject_id, func.max(e.payload["version"].as_integer()))
        .where(
            e.type == "CapsuleVersionPublished",
            e.branch == branch,
            e.subject_id.in_(entity_ids),
            e.superseded_by.is_(None),
        )
        .group_by(e.subject_id)
    )
    return {entity_id: int(v) for entity_id, v in rows.all() if entity_id and v}


async def entity_summaries(
    session: AsyncSession, entities: Sequence[models.Entity]
) -> dict[UUID, CapsuleSummary]:
    """What a card shows of each entity: its capsule summary, with the entity's own main image
    and tags first. Every entity is in the result."""
    capsules = await capsule_summaries(session, [e.id for e in entities])
    versions = await capsule_versions(
        session, [e.id for e in entities if e.lifecycle == "canonical"]
    )
    chosen = {e.thumbnail_asset_id for e in entities if e.thumbnail_asset_id is not None}
    images: dict[UUID, models.Asset] = {}
    if chosen:
        rows = await session.scalars(select(models.Asset).where(models.Asset.id.in_(chosen)))
        images = {a.id: a for a in rows.all()}
    out: dict[UUID, CapsuleSummary] = {}
    for entity in entities:
        summary = capsules.get(entity.id, CapsuleSummary())
        image = images.get(entity.thumbnail_asset_id) if entity.thumbnail_asset_id else None
        if image is not None and (thumbnail := _thumbnail_of(image)) is not None:
            summary = replace(
                summary,
                thumbnail_asset_id=thumbnail,
                image_asset_id=_image_of(image),
                thumbnail_width=image.width,
                thumbnail_height=image.height,
            )
        if entity.id in versions:
            summary = replace(summary, capsule_version=versions[entity.id])
        if entity.tags:
            own = {fold(t) for t in entity.tags}
            tags = (*dict.fromkeys(entity.tags), *(t for t in summary.tags if fold(t) not in own))
            summary = replace(summary, tags=tags)
        out[entity.id] = summary
    return out


def _thumbnail_of(asset: models.Asset) -> UUID | None:
    """The image a card draws for an asset: its derived thumbnail, else the image itself."""
    thumb = asset.meta.get("thumbnail_asset_id")
    if thumb:
        return UUID(str(thumb))
    return asset.id if asset.kind == "image" else None


def _image_of(asset: models.Asset) -> UUID | None:
    return asset.id if asset.kind == "image" else None


def _summary(items: list[tuple[models.CapsuleItem, models.Asset]]) -> CapsuleSummary:
    approved = [(item, asset) for item, asset in items if item.status == "approved"]
    thumbnail: UUID | None = None
    shown: models.Asset | None = None
    for _, asset in approved:
        thumbnail = _thumbnail_of(asset)
        if thumbnail:
            shown = asset
            break
    tags = Counter(tag for item, _ in approved for tag in dict.fromkeys(item.tags))
    return CapsuleSummary(
        thumbnail_asset_id=thumbnail,
        image_asset_id=_image_of(shown) if shown else None,
        thumbnail_width=shown.width if shown else None,
        thumbnail_height=shown.height if shown else None,
        tags=tuple(tag for tag, _ in sorted(tags.items(), key=lambda t: (-t[1], fold(t[0])))),
        references=len(approved),
        anchors=sum(1 for item, _ in approved if item.is_anchor),
        candidates=len(items) - len(approved),
    )


@dataclass(frozen=True, slots=True)
class LibraryEntity:
    entity: models.Entity
    lifecycle: str
    capsule: CapsuleSummary
    rank: int  # how well it answers the search text (0 without one)


async def entity_cards(
    session: AsyncSession, entity_ids: Collection[UUID]
) -> dict[UUID, LibraryEntity]:
    """The card of each of these entities, whatever its lifecycle; unknown ids are left out."""
    if not entity_ids:
        return {}
    e = models.Entity
    entities = list(await session.scalars(select(e).where(e.id.in_(entity_ids))))
    summaries = await entity_summaries(session, entities)
    return {x.id: LibraryEntity(x, x.lifecycle, summaries[x.id], rank=0) for x in entities}


@dataclass(frozen=True, slots=True)
class LibraryQuery:
    """Filters of the library; an empty set keeps everything but `HIDDEN_BY_DEFAULT`."""

    kinds: frozenset[str] = frozenset()
    lifecycles: frozenset[str] = frozenset()
    tags: frozenset[str] = frozenset()  # all of them
    text: str = ""


@dataclass(slots=True)
class Facets:
    """How many entities each filter value would leave, the other filters applied."""

    kinds: dict[str, int] = field(default_factory=dict)
    lifecycles: dict[str, int] = field(default_factory=dict)
    tags: list[tuple[str, int]] = field(default_factory=list)


@dataclass(slots=True)
class Library:
    items: list[LibraryEntity]  # best match first, then by name
    facets: Facets


def _counts(values: Iterable[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))


async def library(
    session: AsyncSession,
    universe_id: UUID,
    query: LibraryQuery,
    *,
    min_similarity: float,
    described_from: int = 3,
    visible: Select[UUID | None] | None = None,
    tag_facets: int = 50,
) -> Library:
    """The universe's entities matching `query`, with the facets of the other filters.

    The search text matches names; from `described_from` characters, summaries and tags too.
    `visible` restricts the canon to the entities created on a branch (EventStore); drafts
    and candidates are always listed. `tag_facets` caps the tag list, most used first.
    """
    stmt = select(models.Entity).where(models.Entity.universe_id == universe_id)
    if visible is not None:
        # Lab entities (drafts, candidates, abandoned drafts) belong to no branch.
        stmt = stmt.where(models.Entity.id.in_(visible) | models.Entity.lifecycle.in_(OFF_BRANCH))
    entities = list((await session.scalars(stmt)).all())
    capsules = await entity_summaries(session, entities)
    text = fold(query.text.removeprefix("@"))
    tags = {fold(t) for t in query.tags}

    found: list[LibraryEntity] = []
    for entity in entities:
        capsule = capsules[entity.id]
        rank = _text_rank(text, entity, capsule, min_similarity, described_from)
        if rank is not None:
            found.append(LibraryEntity(entity, entity.lifecycle, capsule, rank))

    def keeps(
        item: LibraryEntity, *, kind: bool = True, life: bool = True, tag: bool = True
    ) -> bool:
        if kind and query.kinds and item.entity.kind not in query.kinds:
            return False
        if life and not (
            item.lifecycle in query.lifecycles
            if query.lifecycles
            else item.lifecycle not in HIDDEN_BY_DEFAULT
        ):
            return False
        return not (tag and tags and not tags <= {fold(t) for t in item.capsule.tags})

    tag_counts = Counter(t for i in found if keeps(i, tag=False) for t in i.capsule.tags)
    facets = Facets(
        kinds=_counts(i.entity.kind for i in found if keeps(i, kind=False)),
        lifecycles=_counts(i.lifecycle for i in found if keeps(i, life=False)),
        tags=sorted(tag_counts.items(), key=lambda t: (-t[1], fold(t[0])))[:tag_facets],
    )
    items = sorted((i for i in found if keeps(i)), key=sort_key)
    return Library(items=items, facets=facets)


def sort_key(item: LibraryEntity) -> tuple[int, str, str]:
    """Order of the cards, also the pagination cursor: rank, then name."""
    return (item.rank, fold(item.entity.name), item.entity.slug)


def _text_rank(
    text: str,
    entity: models.Entity,
    capsule: CapsuleSummary,
    min_similarity: float,
    described_from: int,
) -> int | None:
    """Rank of the entity for the search text: its name first, then its summary and tags."""
    if not text:
        return 0
    rank = match_rank(text, fold(entity.name), fold(entity.slug), min_similarity)
    if rank is not None:
        return rank
    if len(text) < described_from:
        return None
    if text in fold(entity.description_short) or any(text in fold(t) for t in capsule.tags):
        return DESCRIBED
    return None
