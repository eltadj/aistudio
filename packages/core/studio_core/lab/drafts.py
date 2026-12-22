"""Drafts: entities the Creative Lab works on before they enter the canon (docs/plan.md 8, rev. 2).

A draft is an `entities` row with `lifecycle = 'draft'` and a provisional slug
(`draft-x7k2pq`). It keeps its id up to the canon: a change set whose `EntityCreated` names
that id promotes it (ChangeSetService). Until then the Lab may rename it, retag it, give it
a main image, add profile revisions, or archive it; once proposed it is frozen here.

Lifecycle writes of this module: ∅ → draft, draft → archived. The ledger writes the rest.
"""

from __future__ import annotations

import re
import secrets
import string
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import AlreadyExists, InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir import EntityProfile, PromptDoc
from studio_core.realtime import StreamEvent, publish

# Pages of the library that are not an entity (`/library/gallery`).
RESERVED_SLUGS = frozenset({"gallery"})
DRAFT_SLUG_PREFIX = "draft-"
_SLUG_CHARS = string.ascii_lowercase + string.digits
_SLUG_LENGTH = 6
_SLUG_ATTEMPTS = 8
SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SLUG_MAX = 80
TAG_MAX = 60


class _Unset:
    """Marks a field PATCH leaves alone (None clears the thumbnail)."""


UNSET: Any = _Unset()


@dataclass(frozen=True, slots=True)
class Draft:
    entity: models.Entity
    profile: models.EntityProfile  # the latest revision


def clean_tags(tags: Sequence[str]) -> list[str]:
    """Trimmed, non-empty, without repeats (case and accents count), in the given order."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        tag = " ".join(raw.split())
        if not tag:
            continue
        if len(tag) > TAG_MAX:
            raise InvalidInput(f"a tag has at most {TAG_MAX} characters: '{tag[:20]}…'")
        if tag.casefold() not in seen:
            seen.add(tag.casefold())
            out.append(tag)
    return out


class EntityDraftService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------ reads
    async def get(self, entity_id: UUID, *, lock: bool = False) -> models.Entity:
        stmt = select(models.Entity).where(models.Entity.id == entity_id)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        entity = (await self.session.execute(stmt)).scalar_one_or_none()
        if entity is None:
            raise NotFound(f"entity {entity_id} does not exist")
        return entity

    async def _draft(self, entity_id: UUID) -> models.Entity:
        entity = await self.get(entity_id, lock=True)
        if entity.lifecycle != "draft":
            raise InvalidStateTransition(
                f"entity {entity.slug} is {entity.lifecycle}: only a draft changes in the Lab",
                lifecycle=entity.lifecycle,
            )
        return entity

    async def profiles(
        self, entity_id: UUID, *, before: int | None = None, limit: int = 50
    ) -> list[models.EntityProfile]:
        """Profile revisions, latest first."""
        await self.get(entity_id)
        rev = models.EntityProfile
        stmt = select(rev).where(rev.entity_id == entity_id)
        if before is not None:
            stmt = stmt.where(rev.revision < before)
        stmt = stmt.order_by(rev.revision.desc()).limit(limit)
        return list((await self.session.scalars(stmt)).all())

    # ------------------------------------------------------------ writes
    async def create(self, universe_id: UUID, kind: str, name: str, *, created_by: str) -> Draft:
        """A draft with a provisional slug and an empty profile (revision 1)."""
        if kind not in models.ENTITY_KINDS:
            raise InvalidInput(f"unknown entity kind '{kind}'")
        if await self.session.get(models.Universe, universe_id) is None:
            raise NotFound(f"universe {universe_id} does not exist")
        entity = models.Entity(
            universe_id=universe_id,
            kind=kind,
            slug=await self._provisional_slug(universe_id),
            name=_name(name),
            lifecycle="draft",
            created_by=created_by,
        )
        self.session.add(entity)
        await self.session.flush()
        profile = EntityProfile(kind=kind, name=entity.name, generation_prompt=PromptDoc())
        row = await self._add_revision(entity, profile, created_by)
        await self._notify(entity)
        return Draft(entity, row)

    async def update(
        self,
        entity_id: UUID,
        *,
        name: str | None = None,
        slug: str | None = None,
        tags: Sequence[str] | None = None,
        thumbnail_asset_id: UUID | None = UNSET,
    ) -> models.Entity:
        """Rename, reslug, retag or change the main image of a draft."""
        entity = await self._draft(entity_id)
        if name is not None:
            entity.name = _name(name)
        if slug is not None and slug != entity.slug:
            entity.slug = await self._free_slug(entity, slug)
        if tags is not None:
            entity.tags = clean_tags(tags)
        if thumbnail_asset_id is not UNSET:
            if thumbnail_asset_id is not None:
                asset = await self.session.get(models.Asset, thumbnail_asset_id)
                if asset is None or asset.kind != "image":
                    raise InvalidInput(f"asset {thumbnail_asset_id} is not an image")
            entity.thumbnail_asset_id = thumbnail_asset_id
        await self.session.flush()
        await self._notify(entity)
        return entity

    async def add_profile(
        self, entity_id: UUID, profile: EntityProfile, *, source: str
    ) -> models.EntityProfile:
        """A new profile revision (append-only)."""
        entity = await self._draft(entity_id)
        if profile.kind != entity.kind:
            raise InvalidInput(f"a {entity.kind} cannot take a {profile.kind} profile")
        row = await self._add_revision(entity, profile, source)
        await self._notify(entity)
        return row

    async def archive(self, entity_id: UUID) -> models.Entity:
        """Abandon a draft; its slug is free again. A canonical entity is never archived."""
        entity = await self._draft(entity_id)
        entity.lifecycle = "archived"
        await self.session.flush()
        await self._notify(entity)
        return entity

    # ------------------------------------------------------------ helpers
    async def _add_revision(
        self, entity: models.Entity, profile: EntityProfile, source: str
    ) -> models.EntityProfile:
        rev = models.EntityProfile
        last = await self.session.scalar(
            select(func.max(rev.revision)).where(rev.entity_id == entity.id)
        )
        row = models.EntityProfile(
            entity_id=entity.id,
            revision=(last or 0) + 1,
            profile=profile.model_dump(mode="json"),
            source=source,
        )
        self.session.add(row)
        await self.session.flush()
        await self.session.refresh(row)
        return row

    async def _provisional_slug(self, universe_id: UUID) -> str:
        for _ in range(_SLUG_ATTEMPTS):
            slug = DRAFT_SLUG_PREFIX + "".join(
                secrets.choice(_SLUG_CHARS) for _ in range(_SLUG_LENGTH)
            )
            if not await self._slug_taken(universe_id, slug):
                return slug
        raise AlreadyExists("no free provisional slug; try again")

    async def _free_slug(self, entity: models.Entity, slug: str) -> str:
        if len(slug) > SLUG_MAX or not SLUG_PATTERN.match(slug):
            raise InvalidInput(f"'{slug}' is not a slug (a-z, 0-9 and dashes, {SLUG_MAX} at most)")
        if slug in RESERVED_SLUGS or await self._slug_taken(
            entity.universe_id, slug, but=entity.id
        ):
            raise AlreadyExists(f"an entity with slug '{slug}' already exists", slug=slug)
        return slug

    async def _slug_taken(self, universe_id: UUID, slug: str, but: UUID | None = None) -> bool:
        stmt = select(models.Entity.id).where(
            models.Entity.universe_id == universe_id,
            models.Entity.slug == slug,
            models.Entity.lifecycle != "archived",
        )
        if but is not None:
            stmt = stmt.where(models.Entity.id != but)
        return (await self.session.execute(stmt.limit(1))).first() is not None

    async def _notify(self, entity: models.Entity) -> None:
        await publish(
            self.session,
            StreamEvent(
                type="entity.updated",
                universe_id=entity.universe_id,
                data={"entity_id": str(entity.id), "lifecycle": entity.lifecycle},
            ),
        )


def _name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise InvalidInput("a name cannot be empty")
    return cleaned
