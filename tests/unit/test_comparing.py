"""ST-46: the images of a storyboard, compared with each other."""

from __future__ import annotations

from typing import Any

import pytest

from studio_core.compiler.comparing import (
    BoardDraft,
    Reading,
    Shown,
    lower_board,
    standing,
    to_compare,
)
from studio_core.compiler.continuity import SheetInvalid
from studio_core.ir.continuity import ContinuityNote

ORDER = ["ep1.sh01", "ep1.sh02", "ep1.sh03"]
PEOPLE = {"ep1.sh01": ["mira"], "ep1.sh02": ["mira"], "ep1.sh03": []}


def shown(*shas: str, order: list[str] | None = None) -> list[Shown]:
    return [Shown(shot=s, sha256=sha) for s, sha in zip(order or ORDER, shas, strict=True)]


def seen(shot: str, *who: str) -> dict[str, Any]:
    person = dict.fromkeys(("face", "clothes", "shoes", "hair", "jewellery", "hands"), "seen")
    return {
        "shot": shot,
        "people": [{"who": w, **person} for w in who],
        "furniture": "the bed on the left",
        "light": "morning",
        "gesture": "she turns",
    }


def problem(**more: Any) -> dict[str, Any]:
    return {
        "topic": "shoes",
        "verdict": "contradiction",
        "severity": "high",
        "shots": ["ep1.sh01", "ep1.sh02"],
        "redo": "ep1.sh02",
        "said": "Pieds nus, puis des talons.",
        "fix": "Montrer ses pieds nus.",
    } | more


def lower(problems: list[dict[str, Any]], shots: list[dict[str, Any]] | None = None, **k: Any):  # type: ignore[no-untyped-def]
    if shots is None:
        shots = [seen(s, *PEOPLE[s]) for s in ORDER]
    draft = BoardDraft.model_validate({"shots": shots, "problems": problems})
    return lower_board(draft, ORDER, PEOPLE, k.get("asked", ORDER))


def test_what_contradicts_is_said_with_the_image_to_draw_again() -> None:
    [note] = lower([problem()])
    assert (note.topic, note.shots, note.redo) == ("shoes", ["ep1.sh01", "ep1.sh02"], "ep1.sh02")
    [note] = lower([problem(redo="", topic="story")])
    assert note.redo is None  # the script is wrong, not an image


@pytest.mark.parametrize(
    ("problems", "shots", "why"),
    [
        ([], [seen("ep1.sh01", "mira")], "one entry per shot"),
        ([], [seen("ep1.sh01"), seen("ep1.sh02", "mira"), seen("ep1.sh03")], "mira"),
        ([problem(redo="ep1.sh03")], None, "redo"),
        ([problem(shots=["ep1.sh09"], redo="")], None, "ep1.sh09"),
    ],
)
def test_an_answer_that_skipped_something_is_sent_back(
    problems: list[dict[str, Any]], shots: list[dict[str, Any]] | None, why: str
) -> None:
    with pytest.raises(SheetInvalid) as refused:
        lower(problems, shots)
    assert any(why in e for e in refused.value.errors)


def test_only_the_new_images_are_described_again() -> None:
    [note] = lower([problem()], [seen("ep1.sh02", "mira")], asked=["ep1.sh02"])
    assert note.shots == ["ep1.sh01", "ep1.sh02"]  # and compared with all the others


def note(*shots: str) -> ContinuityNote:
    return ContinuityNote(
        note_id="-".join(shots),
        topic="shoes",
        verdict="contradiction",
        severity="high",
        shots=list(shots),
        said="Non.",
    )


def test_a_new_image_or_a_new_neighbour_is_compared_again() -> None:
    read = Reading(
        seen=shown("a", "b", "c"),
        notes=[note("ep1.sh01"), note("ep1.sh01", "ep1.sh02"), note("ep1.sh03")],
    )
    now = shown("a", "b", "c")
    assert to_compare(None, now) == ORDER and to_compare(read, now) == []
    assert standing(read, now) == read.notes

    # Drawn again: what was said of that image no longer holds, the rest does.
    now = shown("a", "B", "c")
    assert to_compare(read, now) == ["ep1.sh02"]
    assert [n.shots for n in standing(read, now)] == [["ep1.sh01"], ["ep1.sh03"]]

    # T09: a shot taken out makes a new pair of neighbours, never seen side by side.
    now = shown("a", "c", order=["ep1.sh01", "ep1.sh03"])
    assert to_compare(read, now) == ["ep1.sh03"]
    assert [n.shots for n in standing(read, now)] == [["ep1.sh01"]]
