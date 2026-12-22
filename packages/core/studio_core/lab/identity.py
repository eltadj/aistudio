"""How close images are to an entity's references (docs/plan.md 17.5, comparison; L2-04).

The same measure as the capsule's coherence (L1-08): cosine to the centroid of the official
references, with the same threshold. Without an embedder nothing is scored and the answer
says so (ST-17); Claude can then describe what differs (`assist.compare_identity`).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import ObjectStore
from studio_core.assets.embeddings import ImageEmbedder, cosine, normalize
from studio_core.assets.vectors import AssetVectors
from studio_core.config import CapsulesConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.lab.capsule_build import EMBEDDING_UNIT
from studio_core.providers.budget import BudgetGuard, Estimate


@dataclass(frozen=True)
class AssetScore:
    asset_id: uuid.UUID
    identity: float
    below: bool


@dataclass(frozen=True)
class IdentityCheck:
    """`model` is None when no embedder is configured; `reference` when there is nothing to
    compare with."""

    model: str | None
    threshold: float
    reference: Literal["anchors", "approved"] | None
    compared_with: list[uuid.UUID]  # assets
    scores: list[AssetScore]
    cost_usd: Decimal = Decimal(0)


def centroid(vectors: Sequence[Sequence[float]]) -> list[float]:
    units = [normalize(v) for v in vectors]
    return normalize([sum(column) / len(units) for column in zip(*units, strict=True)])


class IdentityService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        store: ObjectStore,
        capsules: CapsulesConfig,
        embedder: ImageEmbedder | None,
        budget: BudgetGuard,
        confirm_above_usd: Decimal | float,
    ) -> None:
        self.session = session
        self.store = store
        self.capsules = capsules
        self.embedder = embedder
        self.budget = budget
        self.confirm_above_usd = confirm_above_usd

    async def _references(
        self, entity_id: uuid.UUID
    ) -> tuple[Literal["anchors", "approved"] | None, list[models.Asset]]:
        """The official images of the entity; before there is one, its approved images."""
        if await self.session.get(models.Entity, entity_id) is None:
            raise NotFound(f"entity {entity_id} not found", entity_id=str(entity_id))
        ci, asset = models.CapsuleItem, models.Asset
        rows = await self.session.execute(
            select(ci.is_anchor, asset)
            .join(asset, asset.id == ci.asset_id)
            .where(ci.entity_id == entity_id, ci.status == "approved", asset.kind == "image")
            .order_by(ci.created_at, ci.id)
        )
        found = [(is_anchor, a) for is_anchor, a in rows]
        anchors = [a for is_anchor, a in found if is_anchor]
        if anchors:
            return "anchors", anchors
        return ("approved" if found else None), [a for _, a in found]

    async def _images(self, asset_ids: Sequence[uuid.UUID]) -> list[models.Asset]:
        rows = await self.session.scalars(
            select(models.Asset).where(models.Asset.id.in_(asset_ids), models.Asset.kind == "image")
        )
        found = {a.id: a for a in rows}
        missing = [str(i) for i in asset_ids if i not in found]
        if missing:
            raise InvalidInput(f"not image(s): {', '.join(missing)}", field="asset_ids")
        return [found[i] for i in dict.fromkeys(asset_ids)]

    async def _todo(self, assets: Sequence[models.Asset]) -> list[models.Asset]:
        if self.embedder is None:
            return []
        missing = set(
            await AssetVectors(self.session, self.embedder.model).missing([a.id for a in assets])
        )
        return [a for a in {a.id: a for a in assets}.values() if a.id in missing]

    async def _estimate(self, count: int) -> Estimate:
        price = Decimal(str(self.embedder.usd_per_image)) if self.embedder else Decimal(0)
        return await self.budget.estimate_usd(
            price * count, confirm_above_usd=self.confirm_above_usd, scope="lab"
        )

    async def estimate(self, entity_id: uuid.UUID, asset_ids: Sequence[uuid.UUID]) -> Estimate:
        """What measuring these images would reserve (nothing for those already measured)."""
        reference, references = await self._references(entity_id)
        images = await self._images(asset_ids)
        todo = await self._todo([*references, *images]) if reference else []
        return await self._estimate(len(todo))

    async def compare(
        self,
        entity_id: uuid.UUID,
        asset_ids: Sequence[uuid.UUID],
        *,
        confirm_usd: float | None = None,
    ) -> IdentityCheck:
        reference, references = await self._references(entity_id)
        images = await self._images(asset_ids)
        threshold = self.capsules.identity_threshold
        compared = [a.id for a in references]
        embedder = self.embedder
        if embedder is None or reference is None:
            return IdentityCheck(
                None if embedder is None else embedder.model, threshold, reference, compared, []
            )
        vectors = AssetVectors(self.session, embedder.model)
        todo = await self._todo([*references, *images])
        cost = Decimal(0)
        if todo:
            (await self._estimate(len(todo))).check_confirmation(confirm_usd)
            price = Decimal(str(embedder.usd_per_image))
            async with self.budget.spend(
                provider=embedder.model,
                usd=price * len(todo),
                units=len(todo),
                unit=EMBEDDING_UNIT,
                scope="lab",
            ) as spend:
                done = await vectors.embed(embedder, self.store, todo)
                cost = price * done
                spend.record(cost, units=done)
        known = await vectors.known([*compared, *(a.id for a in images)])
        target = centroid([known[i] for i in compared])
        scores = []
        for image in images:
            value = round(cosine(known[image.id], target), 4)
            scores.append(AssetScore(image.id, value, value < threshold))
        return IdentityCheck(embedder.model, threshold, reference, compared, scores, cost)
