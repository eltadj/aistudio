"""The gallery of a universe (S11, docs/plan.md 17.5; L2-11): every output, one by one.

Filters read what is already stored: the entities a prompt mentions (or its exploration makes),
the model, what a person decided, whether it serves as a reference, its cost and its day.

« Plus comme celle-ci » compares images by their vectors when an embedder is configured (the
images never read yet are embedded once, paid through BudgetGuard, estimate first). Without
one, and for a video or a sound, it says so and compares what is known for free: who is in it,
the words asked, the cell of a sheet.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Numeric, Select, and_, cast, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import ObjectStore
from studio_core.assets.embeddings import ImageEmbedder
from studio_core.assets.vectors import AssetVectors
from studio_core.config import GalleryConfig
from studio_core.db import models
from studio_core.errors import AlreadyExists, NotFound
from studio_core.lab.capsule_build import EMBEDDING_UNIT
from studio_core.providers.budget import BudgetGuard, Estimate
from studio_core.text_search import fold

Use = Literal["free", "proposed", "reference"]
Method = Literal["image", "words"]
_WORD = re.compile(r"[a-z0-9]{3,}")

g, o, e = models.Generation, models.GenerationOutput, models.Exploration


@dataclass(frozen=True)
class GalleryQuery:
    universe_id: uuid.UUID
    entity_ids: Sequence[uuid.UUID] = ()
    media: Sequence[str] = ()
    states: Sequence[str] = ()
    backend_ids: Sequence[str] = ()
    use: Sequence[Use] = ()
    cost_min: Decimal | None = None
    cost_max: Decimal | None = None
    since: datetime | None = None
    until: datetime | None = None
    text: str = ""


@dataclass(frozen=True)
class GalleryItem:
    output: models.GenerationOutput
    generation: models.Generation
    exploration: models.Exploration | None
    cost_usd: Decimal  # its share of the generation
    use: Use = "free"
    entity_ids: tuple[uuid.UUID, ...] = ()
    likeness: float | None = None  # « plus comme celle-ci », by image


@dataclass(frozen=True)
class Similar:
    method: Method
    items: list[GalleryItem]
    cost_usd: Decimal = Decimal(0)


@dataclass(frozen=True)
class SimilarPlan:
    """What a search by image would read, and pay, before it can compare."""

    method: Method
    model: str | None
    pool: list[uuid.UUID] = field(default_factory=list)  # assets compared
    todo: list[models.Asset] = field(default_factory=list)


def _siblings() -> Any:
    """How many outputs share the cost of a generation."""
    sibling = models.GenerationOutput.__table__.alias("sibling")
    return (
        select(func.count())
        .select_from(sibling)
        .where(sibling.c.generation_id == g.id)
        .correlate(g)
        .scalar_subquery()
    )


def _share() -> Any:
    return cast(g.cost_usd / func.greatest(_siblings(), 1), Numeric(10, 4))


def _used_as(status: str) -> Any:
    ci = models.CapsuleItem
    return exists().where(ci.asset_id == o.asset_id, ci.status == status)


def _about(entity_id: uuid.UUID) -> Any:
    """The entity is mentioned in the prompt, or the exploration makes it."""
    mention = {"segments": [{"kind": "mention", "entity": {"entity_id": str(entity_id)}}]}
    return or_(e.entity_id == entity_id, g.prompt_doc.contains(mention))


def mentioned(generation: models.Generation, exploration: models.Exploration | None) -> set[str]:
    segments = (generation.prompt_doc or {}).get("segments") or []
    found = {str(s["entity"]["entity_id"]) for s in segments if s.get("kind") == "mention"}
    if exploration is not None and exploration.entity_id is not None:
        found.add(str(exploration.entity_id))
    return found


def words(generation: models.Generation) -> set[str]:
    asked = f"{generation.spec.get('prompt') or ''} {generation.instruction or ''}"
    return set(_WORD.findall(fold(asked)))


def _overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


class GalleryService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        store: ObjectStore,
        config: GalleryConfig,
        embedder: ImageEmbedder | None,
        budget: BudgetGuard,
        confirm_above_usd: Decimal | float,
    ) -> None:
        self.session = session
        self.store = store
        self.config = config
        self.embedder = embedder
        self.budget = budget
        self.confirm_above_usd = confirm_above_usd

    # ------------------------------------------------------------------ the list
    def _where(self, stmt: Select[Any], query: GalleryQuery) -> Select[Any]:
        stmt = stmt.where(g.universe_id == query.universe_id)
        stmt = stmt.where(o.state.in_(query.states or ("new", "kept")))
        for entity_id in query.entity_ids:  # every one of them: « Arthur and the laundromat »
            stmt = stmt.where(_about(entity_id))
        if query.media:
            stmt = stmt.where(g.media.in_(query.media))
        if query.backend_ids:
            stmt = stmt.where(g.backend_id.in_(query.backend_ids))
        if query.use:
            approved, candidate = _used_as("approved"), _used_as("candidate")
            wanted = {
                "reference": approved,
                "proposed": and_(candidate, ~approved),
                "free": and_(~approved, ~candidate),
            }
            stmt = stmt.where(or_(*(wanted[u] for u in query.use)))
        if query.cost_min is not None:
            stmt = stmt.where(_share() >= query.cost_min)
        if query.cost_max is not None:
            stmt = stmt.where(_share() <= query.cost_max)
        if query.since is not None:
            stmt = stmt.where(o.created_at >= query.since)
        if query.until is not None:
            stmt = stmt.where(o.created_at < query.until)
        for word in query.text.split():
            asked = func.concat_ws(" ", g.spec["prompt"].astext, g.instruction, e.title)
            tagged = func.array_to_string(o.tags, " ")
            stmt = stmt.where(
                or_(
                    asked.icontains(word, autoescape=True),
                    tagged.icontains(word, autoescape=True),
                )
            )
        return stmt

    @staticmethod
    def _from() -> Select[Any]:
        return (
            select(o, g, e, _share())
            .join(g, g.id == o.generation_id)
            .outerjoin(e, e.id == g.exploration_id)
        )

    async def page(
        self,
        query: GalleryQuery,
        *,
        after: tuple[datetime, uuid.UUID] | None = None,
        limit: int = 50,
    ) -> list[GalleryItem]:
        """Most recent first; `limit + 1` items tell if more follow."""
        stmt = self._where(self._from(), query).order_by(o.created_at.desc(), o.id.desc())
        if after is not None:
            stmt = stmt.where(
                or_(o.created_at < after[0], and_(o.created_at == after[0], o.id < after[1]))
            )
        return await self._items(stmt.limit(limit + 1))

    async def _items(self, stmt: Select[Any]) -> list[GalleryItem]:
        rows: list[Any] = list(await self.session.execute(stmt))
        ci = models.CapsuleItem
        used: dict[uuid.UUID, Use] = {}
        for asset_id, status in await self.session.execute(
            select(ci.asset_id, ci.status).where(
                ci.asset_id.in_([r[0].asset_id for r in rows]),
                ci.status.in_(("approved", "candidate")),
            )
        ):
            if status == "approved" or asset_id not in used:
                used[asset_id] = "reference" if status == "approved" else "proposed"
        return [
            GalleryItem(
                output=r[0],
                generation=r[1],
                exploration=r[2],
                cost_usd=r[3],
                use=used.get(r[0].asset_id, "free"),
                entity_ids=tuple(uuid.UUID(i) for i in sorted(mentioned(r[1], r[2]))),
            )
            for r in rows
        ]

    async def total(self, query: GalleryQuery) -> int:
        stmt = self._where(self._from().with_only_columns(func.count(o.id)), query)
        return int(await self.session.scalar(stmt) or 0)

    async def models_used(self, universe_id: uuid.UUID) -> list[tuple[str, int]]:
        """The models that made something here, most used first: what the filter offers."""
        rows = await self.session.execute(
            select(g.backend_id, func.count(o.id))
            .join(o, o.generation_id == g.id)
            .where(g.universe_id == universe_id)
            .group_by(g.backend_id)
            .order_by(func.count(o.id).desc(), g.backend_id)
        )
        return [(backend, int(n)) for backend, n in rows]

    # ------------------------------------------------------------------ plus comme celle-ci
    async def _target(self, output_id: uuid.UUID) -> GalleryItem:
        found = await self._items(self._from().where(o.id == output_id))
        if not found:
            raise NotFound(f"generation output {output_id} not found")
        return found[0]

    async def plan(self, target: GalleryItem) -> SimilarPlan:
        embedder = self.embedder
        if embedder is None or target.generation.media != "image":
            return SimilarPlan("words", None if embedder is None else embedder.model)
        pool = list(
            await self.session.scalars(
                select(o.asset_id)
                .join(g, g.id == o.generation_id)
                .where(
                    g.universe_id == target.generation.universe_id,
                    g.media == "image",
                    o.state != "rejected",
                )
                .order_by(o.created_at.desc())
                .limit(self.config.similar_pool)
            )
        )
        pool = list(dict.fromkeys([target.output.asset_id, *pool]))
        missing = await AssetVectors(self.session, embedder.model).missing(pool)
        assets = {
            a.id: a
            for a in await self.session.scalars(
                select(models.Asset).where(models.Asset.id.in_(missing))
            )
        }
        return SimilarPlan("image", embedder.model, pool, [assets[i] for i in missing])

    async def _estimate(self, count: int) -> Estimate:
        price = Decimal(str(self.embedder.usd_per_image)) if self.embedder else Decimal(0)
        return await self.budget.estimate_usd(
            price * count, confirm_above_usd=self.confirm_above_usd, scope="lab"
        )

    async def estimate(self, output_id: uuid.UUID) -> tuple[GalleryItem, SimilarPlan, Estimate]:
        target = await self._target(output_id)
        plan = await self.plan(target)
        return target, plan, await self._estimate(len(plan.todo))

    async def similar(
        self,
        output_id: uuid.UUID,
        *,
        limit: int | None = None,
        confirm_usd: float | None = None,
    ) -> Similar:
        """The outputs of the universe most like this one, closest first, without it."""
        limit = limit or self.config.similar_results
        target = await self._target(output_id)
        plan = await self.plan(target)
        if plan.method == "words":
            return Similar("words", await self._by_words(target, limit))
        embedder = self.embedder
        assert embedder is not None  # method "image"
        vectors = AssetVectors(self.session, embedder.model)
        cost = Decimal(0)
        if plan.todo:
            (await self._estimate(len(plan.todo))).check_confirmation(confirm_usd)
            price = Decimal(str(embedder.usd_per_image))
            async with self.budget.spend(
                provider=embedder.model,
                usd=price * len(plan.todo),
                units=len(plan.todo),
                unit=EMBEDDING_UNIT,
                scope="lab",
            ) as spend:
                done = await vectors.embed(embedder, self.store, plan.todo)
                cost = price * done
                spend.record(cost, units=done)
        await vectors.gather(plan.pool)
        [aim] = (await vectors.known([target.output.asset_id])).values()
        ae = models.AssetEmbedding
        # Added to 0 so that Postgres sorts the filtered rows exactly: the index alone could
        # answer with the neighbours of another universe, then lose them to the filter.
        distance = ae.embedding.cosine_distance(aim) + 0
        stmt = (
            self._from()
            .join(ae, and_(ae.asset_id == o.asset_id, ae.model == embedder.model))
            .where(
                g.universe_id == target.generation.universe_id,
                o.state != "rejected",
                o.id != output_id,
            )
            .order_by(distance, o.created_at.desc())
            .add_columns(distance)
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).all()
        near = {r[0].id: 1 - float(r[4]) for r in rows}
        items = await self._items(self._from().where(o.id.in_(near)))
        items.sort(key=lambda i: -near[i.output.id])
        return Similar(
            "image",
            [replace(i, likeness=round(near[i.output.id], 4)) for i in items],
            cost,
        )

    async def _by_words(self, target: GalleryItem, limit: int) -> list[GalleryItem]:
        weights = self.config.similar_words
        pool = await self._items(
            self._from()
            .where(
                g.universe_id == target.generation.universe_id,
                g.media == target.generation.media,
                o.state != "rejected",
                o.id != target.output.id,
            )
            .order_by(o.created_at.desc())
            .limit(self.config.similar_pool)
        )
        who = {str(i) for i in target.entity_ids}
        asked = words(target.generation)
        cell = (target.output.attrs or {}).get("preset")

        def score(item: GalleryItem) -> float:
            same_cell = cell is not None and (item.output.attrs or {}).get("preset") == cell
            return (
                weights.entities * _overlap(who, {str(i) for i in item.entity_ids})
                + weights.words * _overlap(asked, words(item.generation))
                + weights.cell * same_cell
            )

        # A stable sort: between equals, the latest first, as the pool is.
        ranked = sorted(((score(i), i) for i in pool), key=lambda x: -x[0])
        return [i for s, i in ranked if s > 0][:limit]

    # ------------------------------------------------------------------ saved filters
    async def saved(self, universe_id: uuid.UUID) -> list[models.SavedFilter]:
        sf = models.SavedFilter
        return list(
            await self.session.scalars(
                select(sf)
                .where(sf.universe_id == universe_id, sf.screen == "gallery")
                .order_by(sf.created_at, sf.id)
            )
        )

    async def save(
        self, universe_id: uuid.UUID, *, name: str, filters: dict[str, Any], created_by: str
    ) -> models.SavedFilter:
        if await self.session.get(models.Universe, universe_id) is None:
            raise NotFound(f"universe {universe_id} not found", universe_id=str(universe_id))
        name = " ".join(name.split())
        try:
            async with self.session.begin_nested():
                row = models.SavedFilter(
                    universe_id=universe_id, name=name, filters=filters, created_by=created_by
                )
                self.session.add(row)
                await self.session.flush()
        except IntegrityError as exc:
            raise AlreadyExists(f"a filter is already named « {name} »", field="name") from exc
        await self.session.refresh(row)
        return row

    async def forget(self, filter_id: uuid.UUID) -> None:
        row = await self.session.get(models.SavedFilter, filter_id)
        if row is None:
            raise NotFound(f"saved filter {filter_id} not found")
        await self.session.delete(row)
        await self.session.flush()
