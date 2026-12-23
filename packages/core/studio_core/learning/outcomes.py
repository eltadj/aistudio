"""What came of each clip (docs/plan.md 15; ADR 0019): the last word of a person on a take, and
whether a clip was right the first time.

A clip is right the first time when its first version was kept. One the studio repaired by
itself, or that a person refused or had corrected, was not.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.ir.generation import GenerationUnitIR
from studio_core.ir.shot import Framing, ShotIR
from studio_core.learning.calibration import Decision

STUDIO = "agent:"  # a reviewer who is not a person

_SIZE = {
    Framing.ECU: "cu",
    Framing.CU: "cu",
    Framing.MCU: "cu",
    Framing.INSERT: "cu",
    Framing.MS: "ms",
    Framing.MWS: "ms",
    Framing.WS: "ws",
}
_COUNT = {0: "location", 1: "single", 2: "two_chars"}


def shot_class(shot: ShotIR, people: Iterable[UUID]) -> str:
    """How a shot is framed and how many are in it: `cu_single`, `ms_two_chars`, `ws_location`.
    A model may be good at one and bad at another."""
    known = set(people)
    count = sum(p.entity.entity_id in known for p in shot.placements)
    return f"{_SIZE[shot.camera.framing]}_{_COUNT.get(count, 'group')}"


def unit_class(shots: Sequence[ShotIR], people: Iterable[UUID]) -> str:
    """The class of a clip: the one its shots spend the most time in."""
    known = list(people)
    seconds: dict[str, float] = {}
    for shot in shots:
        of = shot_class(shot, known)
        seconds[of] = seconds.get(of, 0) + shot.duration_s
    return max(seconds, key=lambda of: seconds[of])


async def people_among(session: AsyncSession, entities: Collection[UUID]) -> set[UUID]:
    """Those of these entities who are somebody, not a prop."""
    e = models.Entity
    if not entities:
        return set()
    return set(
        await session.scalars(
            select(e.id).where(e.id.in_(entities), e.kind.in_(("character", "creature")))
        )
    )


@dataclass(frozen=True, slots=True)
class Verdict:
    """The last word of a person on a take."""

    take_id: UUID
    kept: bool
    said: float | None  # how sure the studio was, before any correction
    audited: bool  # a clip the studio would have kept by itself
    at: datetime


@dataclass(frozen=True, slots=True)
class FirstPass:
    """A clip whose first version was judged, and whether it was the right one."""

    unit_id: UUID
    take_id: UUID
    kept: bool
    backend_id: str
    shot_class: str
    at: datetime
    said: float | None = None  # how sure the studio was, before any correction
    planner_version: str | None = None  # how its images were chosen (M9-06)


class Outcomes:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def verdicts(self) -> list[Verdict]:
        """Every take a person decided on, the last decision only, oldest first."""
        r, t = models.Review, models.Take
        last = (
            select(r.item_id, r.verdict, r.was_audit, r.created_at)
            .where(r.item_type == "take", ~r.reviewer.startswith(STUDIO))
            .ext(distinct_on(r.item_id))
            .order_by(r.item_id, r.created_at.desc(), r.id)
            .subquery()
        )
        rows = await self.session.execute(
            select(t.id, last.c.verdict, t.raw_confidence, last.c.was_audit, last.c.created_at)
            .join(last, last.c.item_id == t.id)
            .order_by(last.c.created_at, t.id)
        )
        return [
            Verdict(take_id, verdict == "accept", said, audited, at)
            for take_id, verdict, said, audited, at in rows
        ]

    async def first_passes(self, since: datetime | None = None) -> list[FirstPass]:
        """The clips decided on, by the first version that was filmed of each."""
        r, t = models.Review, models.Take
        g, u = models.Generation, models.GenerationUnit
        decided = select(t.unit_id).join(r, r.item_id == t.id).where(r.item_type == "take")
        filmed = (
            select(
                t.id,
                t.unit_id,
                g.backend_id,
                t.raw_confidence,
                g.spec["planner_version"].astext.label("planner"),
            )
            .join(g, g.id == t.generation_id)
            .where(t.unit_id.in_(decided), t.operator == "generate", g.status == "completed")
            .ext(distinct_on(t.unit_id))
            .order_by(t.unit_id, t.created_at, t.id)
            .subquery()
        )
        last = (
            select(r.item_id, r.verdict)
            .where(r.item_type == "take")
            .ext(distinct_on(r.item_id))
            .order_by(r.item_id, r.created_at.desc(), r.id)
            .subquery()
        )
        at = (
            select(func.max(r.created_at))
            .join(t, t.id == r.item_id)
            .where(t.unit_id == u.id, r.item_type == "take")
            .correlate(u)
            .scalar_subquery()
        )
        rows = (
            await self.session.execute(
                select(
                    filmed.c.unit_id,
                    filmed.c.id,
                    filmed.c.backend_id,
                    last.c.verdict,
                    u.unit_ir,
                    at,
                    filmed.c.raw_confidence,
                    filmed.c.planner,
                )
                .join(u, u.id == filmed.c.unit_id)
                .outerjoin(last, last.c.item_id == filmed.c.id)
                .order_by(at, filmed.c.unit_id)
            )
        ).all()
        units = {row[0]: GenerationUnitIR.model_validate(row[4]) for row in rows}
        placed = {
            p.entity.entity_id for unit in units.values() for s in unit.shots for p in s.placements
        }
        people = await people_among(self.session, placed)
        return [
            FirstPass(
                unit_id,
                take_id,
                verdict == "accept",
                backend_id,
                unit_class(units[unit_id].shots, people),
                when,
                said,
                planner,
            )
            for unit_id, take_id, backend_id, verdict, _, when, said, planner in rows
            if since is None or when >= since
        ]


def decisions(verdicts: Iterable[Verdict]) -> list[Decision]:
    """What the studio said and what a person did, where it said something."""
    return [Decision(v.said, v.kept) for v in verdicts if v.said is not None]


__all__ = [
    "FirstPass",
    "Outcomes",
    "Verdict",
    "decisions",
    "people_among",
    "shot_class",
    "unit_class",
]
