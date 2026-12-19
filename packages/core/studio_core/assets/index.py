"""Reference index over capsules: anchors, nearest views by angle, vector search
(docs/plan.md, sections 12 and 15).

The reference planner asks for the anchor of a character and for the view closest to each
camera angle, in the outfit the ledger says the character wears. Embeddings (pgvector,
HNSW cosine index) serve similarity search and the anchor centroid used by the drift guard
and the identity score.

Outfit rule: with an outfit, items of that outfit are used; if there are none, items with
no outfit; never items of another outfit, which would leak the wrong clothes.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from pgvector.sqlalchemy import Vector
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets.embeddings import EMBEDDING_DIM, ImageEmbedder
from studio_core.assets.storage import ObjectStore
from studio_core.db import models
from studio_core.logging import get_logger

VIEW_ROLES = ("anchor", "view", "outfit")

log = get_logger("assets.index")


def yaw_distance(a: int, b: int) -> int:
    """Smallest angle between two yaws, in degrees (0 to 180)."""
    d = abs(a - b) % 360
    return min(d, 360 - d)


@dataclass(frozen=True, slots=True)
class Match:
    item: models.CapsuleItem
    similarity: float


def _by_outfit(items: list[models.CapsuleItem], outfit: str | None) -> list[models.CapsuleItem]:
    if outfit is None:
        return items
    exact = [i for i in items if i.outfit_slug == outfit]
    return exact or [i for i in items if i.outfit_slug is None]


class ReferenceIndex:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _approved(
        self, entity_id: uuid.UUID, roles: Collection[str] | None = None
    ) -> list[models.CapsuleItem]:
        ci = models.CapsuleItem
        stmt = (
            select(ci)
            .where(ci.entity_id == entity_id, ci.status == "approved")
            .order_by(ci.created_at, ci.id)
        )
        if roles is not None:
            stmt = stmt.where(ci.role.in_(roles))
        return list((await self.session.execute(stmt)).scalars())

    # ------------------------------------------------------------------ rule-based lookups
    async def anchors(
        self, entity_id: uuid.UUID, *, outfit: str | None = None, limit: int | None = None
    ) -> list[models.CapsuleItem]:
        """Approved anchors, front view first (smallest |yaw|, unknown yaw last)."""
        items = [i for i in await self._approved(entity_id) if i.is_anchor]
        items = _by_outfit(items, outfit)
        items.sort(key=lambda i: abs(i.view_yaw) if i.view_yaw is not None else 999)
        return items[:limit] if limit is not None else items

    async def nearest_views(
        self,
        entity_id: uuid.UUID,
        yaws: Sequence[int],
        *,
        outfit: str | None = None,
        limit: int = 1,
        exclude: Collection[uuid.UUID] = (),
        roles: Collection[str] = VIEW_ROLES,
    ) -> list[models.CapsuleItem]:
        """Approved views ranked by their angle to the closest requested camera yaw; ties go
        to eye level (smallest |pitch|), then anchors, then the oldest."""
        if not yaws:
            return []
        items = [
            i
            for i in await self._approved(entity_id, roles)
            if i.view_yaw is not None and i.id not in exclude
        ]
        items = _by_outfit(items, outfit)

        def rank(i: models.CapsuleItem) -> tuple[int, int, bool]:
            assert i.view_yaw is not None
            angle = min(yaw_distance(i.view_yaw, y) for y in yaws)
            return angle, abs(i.view_pitch or 0), not i.is_anchor

        return sorted(items, key=rank)[:limit]

    # ------------------------------------------------------------------ vectors
    def _embedded(self, model: str) -> Select[models.CapsuleItem]:
        ci = models.CapsuleItem
        return select(ci).where(
            ci.status == "approved", ci.embedding.is_not(None), ci.embedding_model == model
        )

    async def similar(
        self,
        vector: Sequence[float],
        *,
        model: str,
        entity_id: uuid.UUID | None = None,
        limit: int = 5,
    ) -> list[Match]:
        """Approved items closest to `vector` by cosine similarity (vectors of `model` only)."""
        ci = models.CapsuleItem
        distance = ci.embedding.cosine_distance(list(vector)).label("distance")
        stmt = self._embedded(model).add_columns(distance).order_by(distance).limit(limit)
        if entity_id is not None:
            stmt = stmt.where(ci.entity_id == entity_id)
        rows = (await self.session.execute(stmt)).all()
        return [Match(item, 1.0 - float(d)) for item, d in rows]

    async def anchor_similarity(
        self, entity_id: uuid.UUID, vector: Sequence[float], *, model: str
    ) -> float | None:
        """Cosine similarity of `vector` to the centroid of the entity's embedded anchors;
        None when no anchor is embedded with `model`."""
        ci = models.CapsuleItem
        centroid = func.avg(ci.embedding, type_=Vector(EMBEDDING_DIM))
        stmt = select(1 - centroid.cosine_distance(list(vector))).where(
            ci.entity_id == entity_id,
            ci.status == "approved",
            ci.is_anchor.is_(True),
            ci.embedding.is_not(None),
            ci.embedding_model == model,
        )
        value = (await self.session.execute(stmt)).scalar_one_or_none()
        return float(value) if value is not None else None

    async def embed_pending(
        self,
        embedder: ImageEmbedder,
        store: ObjectStore,
        *,
        roles: Collection[str],
        entity_id: uuid.UUID | None = None,
        batch_size: int = 16,
        limit: int = 256,
    ) -> int:
        """Embed live image references that have no vector from `embedder.model` yet
        (new items, or vectors of an older model). Returns how many were embedded."""
        ci, asset = models.CapsuleItem, models.Asset
        stmt = (
            select(ci, asset.storage_key)
            .join(asset, asset.id == ci.asset_id)
            .where(
                ci.status != "retired",
                ci.role.in_(roles),
                asset.kind == "image",
                or_(ci.embedding.is_(None), ci.embedding_model != embedder.model),
            )
            .order_by(ci.created_at, ci.id)
            .limit(limit)
        )
        if entity_id is not None:
            stmt = stmt.where(ci.entity_id == entity_id)
        rows = (await self.session.execute(stmt)).all()
        for start in range(0, len(rows), batch_size):
            batch = rows[start : start + batch_size]
            images = [await store.get_bytes(key) for _, key in batch]
            vectors = await embedder.embed(images)
            for (item, _), vector in zip(batch, vectors, strict=True):
                item.embedding = vector
                item.embedding_model = embedder.model
            await self.session.flush()
        if rows:
            log.info("capsule.embedded", items=len(rows), model=embedder.model)
        return len(rows)
