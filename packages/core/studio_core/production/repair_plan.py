"""Which repair a clip needs (docs/plan.md 15; ticket M6-07). Pure module.

    ways     what can fix a defect, the preferred way first, on this clip and this model
    group    the defects one repair fixes together
    choose   the cheapest way that has a fair chance, for every defect that counts

One repair at a time: its clip is read again, and what is still wrong is planned then. A
repair makes the whole clip good or a person decides: `production/repairs.py` stops at the
depth and at the number of takes of `config/production.yaml`.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

RepairOperator = Literal["edit", "trim_continue", "redub", "regenerate_shot", "regenerate_unit"]

# In what order they are done when a clip needs several: what remakes images goes first, and a
# line said again comes last, on the images that stay.
ORDER: tuple[RepairOperator, ...] = (
    "regenerate_unit",
    "trim_continue",
    "regenerate_shot",
    "edit",
    "redub",
)

# docs/plan.md 15: the operators of each defect, the preferred one first.
WAYS: Mapping[str, tuple[RepairOperator, ...]] = {
    "ID_DRIFT": ("trim_continue", "regenerate_shot"),
    "ID_SWAP": (),
    "MISSING_ENTITY": ("regenerate_shot",),
    "EXTRA_ENTITY": ("edit", "regenerate_shot"),
    "OUTFIT_MISMATCH": ("edit", "regenerate_shot"),
    "CONTRACT_VIOLATION": ("edit", "regenerate_shot"),
    "PROP_WRONG": ("edit", "regenerate_shot"),
    "SPATIAL_MISMATCH": ("regenerate_shot",),
    "DIALOGUE_MISMATCH": ("redub", "regenerate_shot"),
    "WRONG_SPEAKER": ("redub", "regenerate_shot"),
    "LIPSYNC_OFFSET": ("redub", "regenerate_shot"),
    "STYLE_DRIFT": (),
    "COMPOSITE_LOOK": (),  # the whole picture is in question: from its validated image again
    "CONTINUITY_BREAK": ("edit", "regenerate_shot"),
    "INTENT_MISMATCH": ("edit", "regenerate_shot"),
    "ARTIFACT": ("edit", "regenerate_shot"),
    "DURATION_MISMATCH": (),  # the edit cuts it
}


@dataclass(frozen=True)
class Found:
    """A defect of a take, as the planner reads it."""

    id: UUID
    code: str
    severity: str
    confidence: float
    start_s: float
    end_s: float
    description: str
    fix: str = ""
    shot_id: str | None = None
    entity_id: UUID | None = None
    evidence: Mapping[str, Any] = field(default_factory=dict)

    @property
    def line_id(self) -> str | None:
        found = self.evidence.get("line_id")
        return str(found) if found else None


@dataclass(frozen=True)
class Clip:
    """The clip to repair, and what its model can do."""

    seconds: float
    shots: tuple[str, ...]  # in order
    min_s: int  # the shortest clip its model makes
    max_s: int
    edits: bool
    continues: bool
    speaks: frozenset[str] = frozenset()  # the lines somebody can say again


@dataclass(frozen=True)
class Step:
    """One repair: a take to make."""

    operator: RepairOperator
    defects: tuple[Found, ...]
    shot_id: str | None = None  # regenerate_shot
    line_id: str | None = None  # redub
    cut_s: float | None = None  # trim_continue: what is before is kept
    missing_s: int = 0  # trim_continue: what is made after it


def cut_of(defect: Found, clip: Clip) -> tuple[float, int] | None:
    """Where the clip is still good, and what is missing after. The model makes whole seconds,
    `min_s` at least; what is kept must be long enough for it to read."""
    missing = max(clip.min_s, math.ceil(clip.seconds - defect.start_s - 1e-6))
    cut = round(clip.seconds - missing, 3)
    late = defect.start_s >= clip.seconds / 2
    return (cut, missing) if late and cut >= clip.min_s and missing <= clip.max_s else None


def can(operator: RepairOperator, defect: Found, clip: Clip) -> Step | None:
    """This repair for this defect, when it is possible."""
    one = (defect,)
    match operator:
        case "regenerate_unit":
            return Step(operator, one)
        case "regenerate_shot":
            alone = len(clip.shots) < 2 or defect.shot_id not in clip.shots
            return None if alone else Step(operator, one, shot_id=defect.shot_id)
        case "edit":
            fits = clip.edits and clip.min_s <= clip.seconds <= clip.max_s + 0.5
            return Step(operator, one) if fits else None
        case "trim_continue":
            where = cut_of(defect, clip) if clip.continues else None
            if where is None:
                return None
            return Step(operator, one, cut_s=where[0], missing_s=where[1])
        case "redub":
            line = defect.line_id
            return Step(operator, one, line_id=line) if line in clip.speaks else None


def ways(defect: Found, clip: Clip) -> list[Step]:
    """What can fix a defect, the preferred way first; making the clip again always can."""
    if defect.code == "DURATION_MISMATCH":
        return []
    steps = [can(op, defect, clip) for op in (*WAYS.get(defect.code, ()), "regenerate_unit")]
    return [s for s in steps if s is not None]


def merge(steps: Sequence[Step], *, max_fixes: int) -> list[Step]:
    """One repair for the defects fixed the same way at the same place. An edit takes the few
    clearest: a model that is asked for too much changes what was right."""
    groups: dict[tuple[object, ...], list[Step]] = {}
    for step in steps:
        groups.setdefault((step.operator, step.shot_id, step.line_id), []).append(step)
    merged = []
    for (operator, shot_id, line_id), same in groups.items():
        found = {d.id: d for s in same for d in s.defects}
        defects = sorted(found.values(), key=lambda d: -d.confidence)
        if operator == "edit":
            defects = defects[:max_fixes]
        first = min(same, key=lambda s: s.cut_s if s.cut_s is not None else 0.0)
        merged.append(
            Step(
                operator,  # type: ignore[arg-type]
                tuple(sorted(defects, key=lambda d: (d.start_s, d.code))),
                shot_id=shot_id,  # type: ignore[arg-type]
                line_id=line_id,  # type: ignore[arg-type]
                cut_s=first.cut_s,
                missing_s=first.missing_s,
            )
        )
    return sorted(merged, key=lambda s: ORDER.index(s.operator))


def options(defects: Sequence[Found], clip: Clip, *, max_fixes: int) -> list[Step]:
    """Every repair a person can choose for these defects."""
    return merge([w for d in defects for w in ways(d, clip)], max_fixes=max_fixes)


Price = Callable[[Step], Decimal]
Chance = Callable[[RepairOperator], float]


@dataclass(frozen=True)
class Choice:
    """What to do first, and what repairing everything is expected to cost."""

    step: Step
    usd: Decimal
    total_usd: Decimal
    chance: float


def choose(
    defects: Sequence[Found], clip: Clip, *, price: Price, chance: Chance, max_fixes: int
) -> Choice | None:
    """The best repair of the defects that count: for each, the way that costs the least for
    its chance of success; then the first in `ORDER`. Several repairs that cost as much as the
    whole clip are the whole clip made again."""

    def worth(step: Step) -> float:
        return float(price(step)) / max(chance(step.operator), 0.05)

    best = [min(found, key=worth) for d in defects if (found := ways(d, clip))]
    if not best:
        return None
    steps = merge(best, max_fixes=max_fixes)
    total = sum((price(s) for s in steps), Decimal(0))
    if len(steps) > 1:
        whole = Step("regenerate_unit", tuple(defects))
        if price(whole) <= total:
            steps, total = [whole], price(whole)
    first = steps[0]
    return Choice(first, price(first), total, chance(first.operator))


def success_rate(succeeded: int, tried: int, *, known_after: int, unknown: float) -> float:
    """How often an operator works: a fair guess at first, then the mean of its results
    (Beta(1, 1))."""
    return unknown if tried < known_after else (succeeded + 1) / (tried + 2)


def edit_words(defects: Sequence[Found]) -> str:
    """What the video model is asked: the picture wanted, and nothing else."""
    said = []
    for d in defects:
        words = " ".join((d.fix or d.description).split()).rstrip(" .;")
        if words and words not in said:
            said.append(words)
    return ". ".join(said) + ". Change nothing else." if said else ""


__all__ = [
    "ORDER",
    "WAYS",
    "Choice",
    "Clip",
    "Found",
    "RepairOperator",
    "Step",
    "choose",
    "cut_of",
    "edit_words",
    "options",
    "success_rate",
    "ways",
]
