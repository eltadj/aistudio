"""Which repair a clip needs (M6-07): the operators of docs/plan.md 15, priced."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest

from studio_core.production.repair_plan import (
    Clip,
    Found,
    RepairOperator,
    Step,
    choose,
    cut_of,
    edit_words,
    options,
    success_rate,
)

CLIP = Clip(
    seconds=12.0,
    shots=("sh1", "sh2", "sh3"),
    min_s=4,
    max_s=30,
    edits=True,
    continues=True,
    speaks=frozenset({"l1"}),
)
PER_S = Decimal("0.08")


def found(code: str, start: float = 0, end: float = 1, **more: Any) -> Found:
    words = {"description": "Ce n’est pas ça", "shot_id": "sh2", "confidence": 0.9} | more
    return Found(id=uuid.uuid4(), code=code, severity="high", start_s=start, end_s=end, **words)


def price(step: Step) -> Decimal:
    match step.operator:
        case "trim_continue":
            return PER_S * step.missing_s
        case "regenerate_shot":
            return PER_S * 4
        case "redub":
            return Decimal("0.01")
        case _:
            return PER_S * 12


def best(*defects: Found, clip: Clip = CLIP, **chances: float) -> Step | None:
    made = choose(
        defects,
        clip,
        price=price,
        chance=lambda operator: chances.get(operator, 0.5),
        max_fixes=2,
    )
    return made.step if made else None


def ways(defect: Found, clip: Clip = CLIP) -> set[RepairOperator]:
    return {s.operator for s in options([defect], clip, max_fixes=2)}


def test_the_operators_of_each_defect() -> None:
    line = {"evidence": {"line_id": "l1"}}
    assert ways(found("EXTRA_ENTITY")) == {"edit", "regenerate_shot", "regenerate_unit"}
    assert ways(found("MISSING_ENTITY")) == {"regenerate_shot", "regenerate_unit"}
    assert ways(found("ID_SWAP")) == {"regenerate_unit"}
    assert ways(found("COMPOSITE_LOOK")) == {"regenerate_unit"}
    assert ways(found("DIALOGUE_MISMATCH", **line)) == {
        "redub",
        "regenerate_shot",
        "regenerate_unit",
    }
    # Nobody to say it again: the shot is filmed again.
    assert "redub" not in ways(found("DIALOGUE_MISMATCH", evidence={"line_id": "l9"}))
    assert ways(found("DURATION_MISMATCH")) == set()  # the edit cuts it


def test_a_late_drift_keeps_its_good_beginning() -> None:
    late = found("ID_DRIFT", 7.5, 12)
    assert cut_of(late, CLIP) == (7.0, 5)
    step = best(late)
    assert step is not None and (step.operator, step.cut_s, step.missing_s) == (
        "regenerate_shot",
        None,
        0,
    )
    # One shot only: its end is what costs the least.
    alone = Clip(12, ("sh2",), 4, 30, edits=True, continues=True)
    step = best(late, clip=alone)
    assert step is not None and (step.operator, step.cut_s, step.missing_s) == (
        "trim_continue",
        7.0,
        5,
    )
    assert cut_of(found("ID_DRIFT", 2, 12), CLIP) is None  # too early: hardly anything to keep
    assert cut_of(found("ID_DRIFT", 11.5, 12), CLIP) == (8.0, 4)  # the model makes 4 s at least


def test_the_cheapest_for_its_chance() -> None:
    wrong = found("OUTFIT_MISMATCH")
    step = best(wrong)
    assert step is not None and (step.operator, step.shot_id) == ("regenerate_shot", "sh2")
    step = best(wrong, regenerate_shot=0.05, edit=0.9)
    assert step is not None and step.operator == "edit"


def test_defects_of_one_shot_are_repaired_together() -> None:
    step = best(found("OUTFIT_MISMATCH"), found("PROP_WRONG"))
    assert step is not None and (step.operator, len(step.defects)) == ("regenerate_shot", 2)


def test_repairs_that_cost_the_whole_clip_make_it_again() -> None:
    shots = [found("MISSING_ENTITY", shot_id=s) for s in CLIP.shots]
    step = best(*shots)
    assert step is not None and (step.operator, len(step.defects)) == ("regenerate_unit", 3)


def test_images_are_repaired_before_the_voices() -> None:
    line = found("DIALOGUE_MISMATCH", shot_id="sh1", evidence={"line_id": "l1"})
    step = best(line, found("MISSING_ENTITY"))
    assert step is not None and step.operator == "regenerate_shot"
    assert best(line) == Step("redub", (line,), line_id="l1")


def test_an_edit_takes_the_two_clearest_faults() -> None:
    faults = [found("ARTIFACT", confidence=c, shot_id=None) for c in (0.8, 0.95, 0.9)]
    [edit] = [s for s in options(faults, CLIP, max_fixes=2) if s.operator == "edit"]
    assert {d.confidence for d in edit.defects} == {0.95, 0.9}
    assert edit_words([found("ARTIFACT", fix="Mira has two hands.")]) == (
        "Mira has two hands. Change nothing else."
    )
    assert best() is None


@pytest.mark.parametrize(
    ("succeeded", "tried", "rate"), [(0, 0, 0.5), (9, 9, 0.5), (9, 10, 10 / 12), (0, 10, 1 / 12)]
)
def test_what_is_known_of_an_operator(succeeded: int, tried: int, rate: float) -> None:
    assert success_rate(succeeded, tried, known_after=10, unknown=0.5) == pytest.approx(rate)
