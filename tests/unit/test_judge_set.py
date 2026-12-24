"""The labelled pictures of the judge and how its answers are marked (ticket M6-03)."""

from __future__ import annotations

from pathlib import Path

import pytest

from studio_core.ir.qc import DefectCode
from studio_core.perception.judge import Answer
from studio_core.perception.judge_set import Case, case, load_judge_set, score

CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture(scope="module")
def cases() -> list[Case]:
    labelled = load_judge_set(CONFIG)
    return [case(labelled, p, at_most=24) for p in labelled.pictures]


def says(number: int, verdict: str = "yes", confidence: float = 0.95) -> Answer:
    seen = "Ce n’est pas ça." if verdict == "no" else ""
    return Answer(
        question=number,
        verdict=verdict,  # type: ignore[arg-type]
        confidence=confidence,
        images=[1] if verdict == "no" else [],
        seen=seen,
        fix="",
    )


def test_there_are_pictures_right_and_wrong(cases: list[Case]) -> None:
    assert len(cases) == 21
    assert sum(not c.wrong for c in cases) == 8
    # Every kind of fault a still picture can show.
    codes = {q.code for c in cases for q in c.questions if q.number in c.wrong}
    assert codes == {
        DefectCode.MISSING_ENTITY, DefectCode.EXTRA_ENTITY, DefectCode.OUTFIT_MISMATCH,
        DefectCode.ID_DRIFT, DefectCode.ARTIFACT, DefectCode.CONTRACT_VIOLATION,
        DefectCode.SPATIAL_MISMATCH, DefectCode.PROP_WRONG, DefectCode.STYLE_DRIFT,
        DefectCode.COMPOSITE_LOOK,
    }  # fmt: skip
    for c in cases:
        for name in [c.picture.image, *(file for _, file in c.references)]:
            assert (CONFIG / "evals" / "judge" / name).stat().st_size > 1000, name


def test_perfect_eyes_get_full_marks(cases: list[Case]) -> None:
    marks = score(
        [
            (c, [says(q.number, "no" if q.number in c.wrong else "yes") for q in c.questions])
            for c in cases
        ]
    )
    assert (marks.found, marks.faults, marks.invented) == (13, 13, 0)
    assert marks.metrics() == {"recall": 1.0, "precision": 1.0, "accuracy": 1.0}
    assert marks.mistakes == []


def test_a_judge_who_likes_everything_misses_every_fault(cases: list[Case]) -> None:
    marks = score([(c, [says(q.number) for q in c.questions]) for c in cases])
    assert marks.recall == 0 and marks.invented == 0
    assert {m.kind for m in marks.mistakes} == {"missed"} and len(marks.mistakes) == 13
    assert marks.accuracy > 0.8  # which is why the accuracy alone says little


def test_faults_invented_and_doubts_are_told_apart(cases: list[Case]) -> None:
    one = cases[0]
    first, second, *others = [q.number for q in one.questions]
    answers = [says(first, "no"), says(second, "cannot_tell"), *(says(n) for n in others)]
    marks = score([(one, answers)])
    assert (marks.invented, marks.unsure) == (1, 1)
    assert [m.kind for m in marks.mistakes] == ["invented", "unsure"]
    # A « no » production would not count does not count here either.
    assert score([(one, answers)], sure=lambda code, confidence: confidence > 0.99).invented == 0


def test_what_can_be_argued_is_not_marked(cases: list[Case]) -> None:
    [pencil] = [c for c in cases if c.picture.image.startswith("20-")]
    answers = [
        says(q.number, "no" if q.number in pencil.either | pencil.wrong else "yes")
        for q in pencil.questions
    ]
    assert score([(pencil, answers)]).mistakes == []
