"""From what was seen and heard to a verdict (docs/plan.md 15; ticket M6-05).

    Check   one thing looked at: a row of `qc_checks`, right or wrong
    Fault   one thing that is wrong: a row of `defects`, with how sure the studio is of it
    Report  a clip read: its checks, its faults, and `confidence`, the chance that a person
            would keep it. None: nobody could judge it, and the studio says so.

Pure module; `production/quality.py` fills the reports, `production/takes.py` writes them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from studio_core.config import VerdictConfig
from studio_core.ir.qc import DefectCode
from studio_core.ir.shot import Severity
from studio_core.perception.cuts import ShotWindow


@dataclass(frozen=True)
class Check:
    kind: str  # duration, cuts, dialogue, voice, identity, style, judge
    passed: bool | None  # None: could not be told
    score: float | None = None
    shot_id: str | None = None
    entity_id: UUID | None = None
    predicate_id: str | None = None
    start_s: float | None = None
    end_s: float | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Fault:
    code: DefectCode
    severity: Severity
    confidence: float
    start_s: float
    end_s: float
    description: str  # for the person, in the language of the console
    fix: str = ""  # for the video model, in English
    shot_id: str | None = None
    entity_id: UUID | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Seen:
    """Somebody recognised at a moment of a clip: what the studio learns their face from, once a
    person has decided on the clip (M9-04)."""

    entity_id: UUID
    at_s: float
    vector: Sequence[float]
    model: str  # what the vector was made by


@dataclass(frozen=True)
class Report:
    checks: list[Check]
    faults: list[Fault]
    windows: list[ShotWindow]
    confidence: float | None
    missing: list[str] = field(default_factory=list)  # who could not do their part, and why
    figures: list[Seen] = field(default_factory=list)


def counts(code: str, confidence: float, config: VerdictConfig) -> bool:
    """The studio is sure enough of this defect to say it."""
    return confidence >= config.thresholds.get(code, 0.7)


def blocks(code: str, severity: str, confidence: float, config: VerdictConfig) -> bool:
    """A defect that keeps a clip out of the episode until somebody decides."""
    return severity in ("high", "blocker") and counts(code, confidence, config)


def confidence_of(
    faults: Sequence[Fault], unanswered: int, config: VerdictConfig, *, unanswered_costs: float
) -> float:
    """The chance that a person keeps the clip: each fault takes its weight, as much as the
    studio is sure of it. Calibrated on the person's own verdicts later (M9-05)."""
    left = config.best
    for fault in faults:
        left *= 1 - config.weights[fault.severity] * fault.confidence
    return round(max(0.0, left * (1 - unanswered_costs) ** unanswered), 4)


def audited(take_id: UUID, share: float) -> bool:
    """One clip in ten the studio would keep by itself is looked at by a person all the same:
    the same ones however often this is asked."""
    return (take_id.int % 10_000) < share * 10_000


__all__ = ["Check", "Fault", "Report", "audited", "blocks", "confidence_of", "counts"]
