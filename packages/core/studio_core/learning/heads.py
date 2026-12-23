"""Learning the faces of a universe (docs/plan.md 15; ticket M9-04, ADR 0019).

The quality control keeps a few moments of each person it recognised in a clip
(`identity_figures`). Once a person has decided on that clip, they say who looks like whom, and
once a week each universe that has enough of them learns a head (`identity_head.py`), kept in
`identity_heads`. The last one is in force when it tells the characters apart better than the
vectors alone, on clips it has not seen.

It learns from what is stored: no image is embedded, no service is called.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets.vectors import AssetVectors
from studio_core.config import HeadConfig
from studio_core.db import models
from studio_core.ir.qc import DefectCode
from studio_core.learning.identity_head import Figure, IdentityHead, Trained, train
from studio_core.learning.outcomes import Outcomes
from studio_core.logging import get_logger

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("learning.heads")

NOT_THEM = (DefectCode.ID_DRIFT.value, DefectCode.ID_SWAP.value)


@dataclass(frozen=True)
class Known:
    """How many good images the studio has of somebody."""

    name: str
    figures: int


@dataclass(frozen=True)
class UniverseFaces:
    name: str
    slug: str
    people: Sequence[Known]
    head: models.IdentityHead | None


@dataclass(frozen=True)
class Material:
    """What a universe can learn from."""

    figures: Sequence[Figure]
    references: dict[str, list[list[float]]]


class Heads:
    """What the database holds of the faces of a universe."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def last(self, universe_id: UUID, model: str) -> models.IdentityHead | None:
        h = models.IdentityHead
        found: models.IdentityHead | None = await self.session.scalar(
            select(h)
            .where(h.universe_id == universe_id, h.model == model)
            .order_by(h.created_at.desc())
            .limit(1)
        )
        return found

    async def in_force(self, episode_id: UUID, model: str) -> IdentityHead | None:
        """What the checks of this episode see faces through; None: the vectors as they are."""
        universe_id = await self.session.scalar(
            select(models.Series.universe_id)
            .join(models.Episode, models.Episode.series_id == models.Series.id)
            .where(models.Episode.id == episode_id)
        )
        row = await self.last(universe_id, model) if universe_id else None
        return head_of(row) if row is not None and row.active else None

    async def universes(self, model: str) -> list[UUID]:
        """Those that have figures to learn from."""
        f, e = models.IdentityFigure, models.Entity
        return list(
            await self.session.scalars(
                select(e.universe_id)
                .join(f, f.entity_id == e.id)
                .where(f.model == model)
                .distinct()
                .order_by(e.universe_id)
            )
        )

    async def material(self, universe_id: UUID, model: str, most: int) -> Material:
        """The figures of the clips a person decided on, the last `most` of each character, and
        their official references. A clip kept says « this is them »; one refused for somebody's
        face says « this is not », at the moment the studio had seen it."""
        f, e, t, d = models.IdentityFigure, models.Entity, models.Take, models.Defect
        kept = {v.take_id: v.kept for v in await Outcomes(self.session).verdicts()}
        spoiled: dict[tuple[UUID, str], list[tuple[int, int]]] = defaultdict(list)
        for take_id, evidence, start, end in await self.session.execute(
            select(d.take_id, d.evidence, d.t_start_ms, d.t_end_ms).where(
                d.take_id.in_(kept), d.code.in_(NOT_THEM), d.status != "wontfix"
            )
        ):
            spoiled[take_id, str(evidence.get("entity_id"))].append((start or 0, end or 0))
        rank = func.row_number().over(
            partition_by=f.entity_id, order_by=(t.created_at.desc(), f.take_id, f.at_ms)
        )
        last = (
            select(f.take_id, f.entity_id, f.at_ms, f.vector, rank.label("n"))
            .join(t, t.id == f.take_id)
            .join(e, e.id == f.entity_id)
            .where(e.universe_id == universe_id, f.model == model, f.take_id.in_(kept))
            .subquery()
        )
        figures = []
        for take_id, who, at_ms, vector in await self.session.execute(
            select(last.c.take_id, last.c.entity_id, last.c.at_ms, last.c.vector)
            .where(last.c.n <= most)
            .order_by(last.c.entity_id, last.c.n)
        ):
            wrong = any(a <= at_ms <= b for a, b in spoiled.get((take_id, str(who)), ()))
            if kept[take_id] != wrong:
                figures.append(Figure(str(who), str(take_id), vector, right=not wrong))
        return Material(figures, await self._references({UUID(x.who) for x in figures}, model))

    async def _references(self, people: set[UUID], model: str) -> dict[str, list[list[float]]]:
        """The vectors of the official images of these characters, those already known."""
        c = models.CapsuleItem
        rows = list(
            await self.session.execute(
                select(c.entity_id, c.asset_id)
                .where(c.entity_id.in_(people), c.is_anchor, c.status == "approved")
                .order_by(c.entity_id, c.created_at, c.id)
            )
        )
        known = await AssetVectors(self.session, model).known([a for _, a in rows])
        found: dict[str, list[list[float]]] = defaultdict(list)
        for who, asset_id in rows:
            if asset_id in known:
                found[str(who)].append(known[asset_id])
        return dict(found)

    async def keep(self, universe_id: UUID, model: str, made: Trained) -> models.IdentityHead:
        row = models.IdentityHead(
            universe_id=universe_id,
            model=model,
            figures=made.figures,
            measured_on=made.seen_after,
            kept=made.head.weights.shape[0],
            weights=made.head.weights.astype("<f4").tobytes(),
            scale=[[round(x, 6), round(y, 6)] for x, y in made.head.scale],
            gap_before=made.before.gap,
            gap_after=made.after.gap,
            mistakes_before=made.before.mistakes,
            mistakes_after=made.after.mistakes,
            active=made.better,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def prune(self, universe_id: UUID, model: str, most: int) -> None:
        """Older figures are no longer learned from: they go."""
        f, e = models.IdentityFigure, models.Entity
        rank = func.row_number().over(
            partition_by=f.entity_id, order_by=(f.created_at.desc(), f.at_ms)
        )
        ranked = (
            select(f.id, rank.label("n"))
            .join(e, e.id == f.entity_id)
            .where(e.universe_id == universe_id, f.model == model)
            .subquery()
        )
        await self.session.execute(
            delete(f).where(f.id.in_(select(ranked.c.id).where(ranked.c.n > 2 * most)))
        )

    async def faces(self, model: str, most: int) -> list[UniverseFaces]:
        """What the page « Qualité » says of each universe."""
        out = []
        for universe_id in await self.universes(model):
            universe = await self.session.get(models.Universe, universe_id)
            assert universe is not None
            counts = count(await self.material(universe_id, model, most))
            names = {
                str(i): name
                for i, name in await self.session.execute(
                    select(models.Entity.id, models.Entity.name).where(
                        models.Entity.id.in_([UUID(who) for who in counts])
                    )
                )
            }
            out.append(
                UniverseFaces(
                    name=universe.name,
                    slug=universe.slug,
                    people=[
                        Known(names[who], n)
                        for who, n in sorted(counts.items(), key=lambda x: (-x[1], names[x[0]]))
                    ],
                    head=await self.last(universe_id, model),
                )
            )
        return out


def head_of(row: models.IdentityHead) -> IdentityHead:
    weights = np.frombuffer(row.weights, dtype="<f4").reshape(row.kept, -1).astype(np.float64)
    return IdentityHead(weights, tuple((x, y) for x, y in row.scale))


def count(material: Material) -> dict[str, int]:
    """The good images of each character."""
    found: dict[str, int] = defaultdict(int)
    for figure in material.figures:
        found[figure.who] += figure.right
    return dict(found)


def ready(material: Material, config: HeadConfig) -> Material | None:
    """The characters there are enough images of, and that have official references; None: there
    are not two of them yet, and nobody to tell apart."""
    enough = {
        who
        for who, n in count(material).items()
        if n >= config.min_figures and who in material.references
    }
    if len(enough) < 2:
        return None
    return Material(
        [f for f in material.figures if f.who in enough],
        {who: v for who, v in material.references.items() if who in enough},
    )


class FaceLearning:
    """The week of the faces: each universe, when its last lesson is old enough."""

    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    async def learn(self, now: datetime | None = None) -> list[UUID]:
        """The universes that learned a head tonight. The computation holds no session."""
        deps, now = self.deps, now or datetime.now(UTC)
        if deps.embedder is None or deps.learning is None or deps.qc is None:
            return []
        model, config = deps.embedder.model, deps.learning.identity_head
        async with deps.db.session() as s:
            universes = await Heads(s).universes(model)
        learned = []
        for universe_id in universes:
            async with deps.db.session() as s:
                heads = Heads(s)
                last = await heads.last(universe_id, model)
                if last and now - last.created_at < timedelta(days=config.every_days):
                    continue
                material = ready(
                    await heads.material(universe_id, model, config.max_figures), config
                )
            if material is None:
                continue
            made = await asyncio.to_thread(
                train, material.figures, material.references, config, deps.qc.identity
            )
            async with deps.db.session() as s:
                row = await Heads(s).keep(universe_id, model, made)
                await Heads(s).prune(universe_id, model, config.max_figures)
                active = row.active
            learned.append(universe_id)
            log.info(
                "learning.faces",
                universe_id=str(universe_id),
                figures=made.figures,
                before=round(made.before.gap, 3),
                after=round(made.after.gap, 3),
                active=active,
            )
        return learned


__all__ = [
    "FaceLearning",
    "Heads",
    "Known",
    "Material",
    "UniverseFaces",
    "count",
    "head_of",
    "ready",
]
