"""ST-49: the labelled films, and how the eyes of the studio are marked on them. Free: no call."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from studio_core.ir.continuity import ContinuityNote
from studio_core.ir.qc import DefectCode
from studio_core.perception.continuity_set import (
    FILE,
    OF_CODE,
    ContinuitySet,
    Film,
    instants_of,
    load_continuity_set,
    mark,
    metrics,
    remark,
    remark_of_clip,
    sheet_of,
    shots_of,
    story_of,
)

CONFIG = Path(__file__).resolve().parents[2] / "config"
SET = load_continuity_set(CONFIG / FILE)
FILMS = {f.name: f for f in SET.films}


def test_the_set_covers_the_tests_of_the_audit_and_every_drawing_is_there() -> None:
    folder = CONFIG / "evals" / SET.image_dir
    used = {i for f in SET.films for p in f.shots for i in p.images}
    used |= {x.image for x in [*SET.people.values(), *SET.places.values()] if x.image}
    assert used == {p.name for p in folder.glob("*.png")}
    # T01 shoes, T02 clothes, T03 room, T04 door, T05 face, T08 a gesture done twice.
    topics = {t for f in SET.films for label in f.wrong for t in label.topics}
    assert topics >= {"shoes", "clothes", "room", "action", "face", "story", "hands"}
    # As many traps as mistakes: an eye that blames everything is not a good one.
    wrong, fine = (sum(len(getattr(f, k)) for f in SET.films) for k in ("wrong", "fine"))
    assert wrong == 7 and fine >= wrong and not FILMS["right"].wrong


def test_a_film_is_described_as_production_describes_it() -> None:
    film = FILMS["shoes-shown"]
    shots, story = shots_of(film), story_of(film)
    assert [s.shot_id for s in shots] == [f"ep1.sh0{n}" for n in range(1, 5)]
    # Each shot stands on a beat of its scene.
    at = [(s.time.scene, s.time.beat) for s in shots]
    assert at == [(1, 1), (1, 2), (1, 3), (2, 1)]
    assert [len(s.beats) for s in story.scenes] == [3, 1]
    assert [s.time_of_day for s in story.scenes] == ["day", "night"]
    assert sheet_of(SET, film) is None
    sheet = sheet_of(SET, FILMS["shoes"])
    assert sheet and sheet.worn("ep1.sh03")[0].shoes == "bare feet"
    assert "door on the left" in sheet.rooms[0].layout

    images = instants_of(film, 0.7, 48)
    assert [i.image for i in images][1:3] == ["shown-2a.png", "shown-2b.png"]
    assert [i.moment.at_s for i in images] == [0, 3, 4.5, 6, 9]
    only = instants_of(film, 2, 24, only="ep1.sh02")
    assert [i.moment.at_s for i in only] == [3, 4.5]


REAL: dict[str, Any] = {
    "name": "real",
    "story": "s",
    "place": "p",
    "video": "film.mp4",
    "cuts": [0, 2, 5.5],
    "shots": [{"says": "a", "shows": []}, {"says": "b", "shows": []}],
}


def test_a_real_film_is_cut_where_it_says() -> None:
    film = Film.model_validate(REAL)
    assert [s.duration_s for s in shots_of(film)] == [2, 3.5]
    images = instants_of(film, 1, 48)
    assert images[0].moment.at_s < 0.1 and images[-1].moment.at_s > 5.4
    assert {i.moment.shot for i in images if i.moment.at_s < 2} == {"ep1.sh01"}


@pytest.mark.parametrize(
    "wrong",
    [
        {"cuts": [0, 2]},
        {"video": None},
        {"wrong": [{"topics": ["room"], "shots": [3], "what": "x"}]},
    ],
)
def test_a_description_that_does_not_hold_is_refused(wrong: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Film.model_validate(REAL | wrong)


def test_nobody_unknown_is_in_a_film() -> None:
    given = {"version": 1, "series": "s", "style": "", "people": {}, "places": {"p": {"name": "p"}}}
    ContinuitySet.model_validate(given | {"films": [REAL]})
    shots = [{"says": "a", "shows": ["mira"]}, {"says": "b", "shows": []}]
    with pytest.raises(ValidationError, match="unknown mira"):
        ContinuitySet.model_validate(given | {"films": [REAL | {"shots": shots}]})


def note(topic: str, *shots: int, **more: Any) -> ContinuityNote:
    given = {"note_id": "n", "topic": topic, "severity": "high", "said": topic}
    return ContinuityNote.model_validate(
        given | {"shots": [f"ep1.sh{n:02d}" for n in shots]} | more
    )


def test_a_mistake_is_found_by_whoever_says_it_first_and_a_doubt_finds_nothing() -> None:
    film = FILMS["door"]
    said = [
        remark("board", note("face", 1, 3)),
        remark("film", note("face", 3, severity="medium")),
        remark("film", note("action", 2, verdict="uncertain")),
        remark("film", note("face", 4)),
        remark_of_clip(1, DefectCode.INTENT_MISMATCH, "flat", stops=False),
    ]
    marks = mark(film, said)
    door, face = marks.found
    assert door.eyes == [] and [label.what for label in marks.missed] == [door.label.what]
    assert face.eyes == ["board", "film"] and face.stopped == "board"
    # The same face, sad: invented, and the report says what it is. What is no matter of
    # continuity is neither.
    [(wrong, really)] = marks.invented
    assert wrong.shots == {4} and "sad" in really
    assert metrics([marks], "film") == {"recall": 0.5, "precision": 0.5}
    assert metrics([marks], "clips") == {"recall": 0, "precision": 1}


def test_a_defect_of_a_clip_speaks_the_same_language() -> None:
    marks = mark(
        FILMS["shoes"], [remark_of_clip(3, DefectCode.OUTFIT_MISMATCH, "bottes", stops=True)]
    )
    assert marks.found[0].eyes == ["clips"] and marks.found[0].stopped == "clips"
    assert OF_CODE[DefectCode.CONTINUITY_BREAK] >= {"room", "hands", "light"}
