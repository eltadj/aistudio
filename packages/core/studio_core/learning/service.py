"""What the studio learns each night (docs/plan.md 15; ADR 0019), free: it reads the database.

`calibrate` learns how sure to be of a clip; `confidence` reads the result for the page
« Qualité ».
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import LearningConfig
from studio_core.db import models
from studio_core.learning.calibration import Bin, Curve, calibrate
from studio_core.learning.outcomes import FirstPass, Outcomes, Verdict, decisions
from studio_core.learning.references import RULES, ReferenceLearning, Stage, Try
from studio_core.logging import get_logger

log = get_logger("learning")


async def last_calibration(session: AsyncSession) -> models.Calibration | None:
    c = models.Calibration
    found: models.Calibration | None = await session.scalar(
        select(c).order_by(c.created_at.desc()).limit(1)
    )
    return found


def curve_of(row: models.Calibration | None) -> Curve | None:
    """The correction in force; None: what the quality control says is said as it is."""
    if row is None or not row.active:
        return None
    return Curve(tuple((x, y) for x, y in row.points))


async def confidence_curve(session: AsyncSession) -> Curve | None:
    return curve_of(await last_calibration(session))


@dataclass(frozen=True)
class ConfidenceReport:
    """How much what the studio says of a clip is worth."""

    decided: int  # the clips a person decided on, that the studio had an opinion on
    needed: int  # from how many it corrects itself
    calibration: models.Calibration | None
    first: Sequence[FirstPass]  # of the last days
    days: int
    audits: Sequence[Verdict]


@dataclass(frozen=True)
class WayReport:
    label: str | None  # None: the rules
    tries: Sequence[Try]


@dataclass(frozen=True)
class ReferencesReport:
    """Whether the images of a clip are better chosen by what was learned (M9-06)."""

    stage: Stage
    decided: int
    needed: int
    trial: int
    learned: Sequence[Try]
    rules: Sequence[Try]
    ways: Sequence[WayReport]  # whoever picked them


class LearningService:
    def __init__(self, session: AsyncSession, config: LearningConfig) -> None:
        self.session = session
        self.config = config
        self.outcomes = Outcomes(session)

    async def calibrate(self) -> models.Calibration | None:
        """Learn from every decision so far. Nothing new since the last time: nothing is done."""
        config = self.config.confidence
        verdicts = [v for v in await self.outcomes.verdicts() if v.said is not None]
        if len(verdicts) < config.min_decisions:
            return None
        last = await last_calibration(self.session)
        until = max(v.at for v in verdicts)
        if last is not None and (last.decisions, last.until) == (len(verdicts), until):
            return last
        found = calibrate(
            decisions(verdicts), folds=config.folds, count=config.bins, prior=config.prior
        )
        row = models.Calibration(
            decisions=found.n,
            until=until,
            points=[[round(x, 4), round(y, 4)] for x, y in found.curve.points],
            error_before=found.error_before,
            error_after=found.error_after,
            bins={"before": _bins(found.before), "after": _bins(found.after)},
            active=found.better,
        )
        self.session.add(row)
        await self.session.flush()
        await self._correct(curve_of(row))
        log.info(
            "learning.calibrated",
            decisions=found.n,
            before=round(found.error_before, 3),
            after=round(found.error_after, 3),
            active=found.better,
        )
        return row

    async def _correct(self, curve: Curve | None) -> None:
        """The clips that wait for a person say it the new way; one decided on keeps what it
        said that day."""
        t = models.Take
        rows = await self.session.execute(
            select(t.id, t.raw_confidence).where(
                t.status == "needs_review", t.raw_confidence.is_not(None)
            )
        )
        for take_id, raw in rows.all():
            await self.session.execute(
                update(t)
                .where(t.id == take_id)
                .values(take_confidence=curve(raw) if curve and raw is not None else raw)
            )

    async def confidence(self, now: datetime | None = None) -> ConfidenceReport:
        verdicts = await self.outcomes.verdicts()
        days = self.config.first_pass_days
        since = (now or datetime.now(UTC)) - timedelta(days=days)
        return ConfidenceReport(
            decided=sum(v.said is not None for v in verdicts),
            needed=self.config.confidence.min_decisions,
            calibration=await last_calibration(self.session),
            first=await self.outcomes.first_passes(since),
            days=days,
            audits=[v for v in verdicts if v.audited],
        )

    async def references(self) -> ReferencesReport:
        config = self.config.references
        policy = await ReferenceLearning(self.session, config).policy()
        labels = {RULES: None, **{name: way.label for name, way in config.ways.items()}}
        return ReferencesReport(
            stage=policy.stage,
            decided=len(policy.tries),
            needed=config.needed,
            trial=config.trial,
            learned=policy.learned,
            rules=policy.rules,
            ways=[
                WayReport(label, [t for t in policy.tries if t.way == name])
                for name, label in labels.items()
            ],
        )


def _bins(found: Sequence[Bin]) -> list[dict[str, Any]]:
    return [{"said": round(b.said, 4), "kept": round(b.kept, 4), "n": b.n} for b in found]


__all__ = [
    "ConfidenceReport",
    "LearningService",
    "ReferencesReport",
    "WayReport",
    "confidence_curve",
    "curve_of",
    "last_calibration",
]
