"""The vector of any image (ADR 0009): read where it exists, embedded once where it does not.

A reference keeps its vector on `capsule_items`; every other image has it in
`asset_embeddings`. Embedding is paid: the caller reserves `missing(...)` images through
BudgetGuard before `embed(...)`.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets.embeddings import ImageEmbedder
from studio_core.assets.storage import ObjectStore
from studio_core.db import models


class AssetVectors:
    def __init__(self, session: AsyncSession, model: str) -> None:
        self.session = session
        self.model = model

    async def known(self, asset_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, list[float]]:
        """The vectors of this model already stored, by asset."""
        if not asset_ids:
            return {}
        ae, ci = models.AssetEmbedding, models.CapsuleItem
        found: dict[uuid.UUID, list[float]] = {}
        items = await self.session.execute(
            select(ci.asset_id, ci.embedding).where(
                ci.asset_id.in_(asset_ids),
                ci.embedding.is_not(None),
                ci.embedding_model == self.model,
            )
        )
        found.update({a: [float(x) for x in v] for a, v in items if v is not None})
        rows = await self.session.execute(
            select(ae.asset_id, ae.embedding).where(
                ae.asset_id.in_(asset_ids), ae.model == self.model
            )
        )
        found.update({a: [float(x) for x in v] for a, v in rows})
        return found

    async def gather(self, asset_ids: Collection[uuid.UUID]) -> None:
        """Copy the vectors kept on references to `asset_embeddings`, where a search orders by
        distance. Nothing is embedded."""
        ae, ci = models.AssetEmbedding, models.CapsuleItem
        rows = (
            select(ci.asset_id, ci.embedding_model, ci.embedding)
            .distinct(ci.asset_id)
            .where(
                ci.asset_id.in_(asset_ids),
                ci.embedding.is_not(None),
                ci.embedding_model == self.model,
            )
        )
        await self.session.execute(
            insert(ae)
            .from_select(["asset_id", "model", "embedding"], rows)
            .on_conflict_do_nothing()
        )

    async def missing(self, asset_ids: Collection[uuid.UUID]) -> list[uuid.UUID]:
        known = await self.known(asset_ids)
        return [a for a in dict.fromkeys(asset_ids) if a not in known]

    async def embed(
        self,
        embedder: ImageEmbedder,
        store: ObjectStore,
        assets: Sequence[models.Asset],
        *,
        batch_size: int = 16,
    ) -> int:
        """Embed these images and keep their vectors. Two calls at once keep the first."""
        for start in range(0, len(assets), batch_size):
            batch = assets[start : start + batch_size]
            images = [await store.get_bytes(a.storage_key) for a in batch]
            vectors = await embedder.embed(images)
            await self.session.execute(
                insert(models.AssetEmbedding)
                .values(
                    [
                        {"asset_id": a.id, "model": embedder.model, "embedding": v}
                        for a, v in zip(batch, vectors, strict=True)
                    ]
                )
                .on_conflict_do_nothing()
            )
        return len(assets)
