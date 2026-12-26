"""Which images a new one is drawn after, and what the sheet says of it (ADR 0023; ST-45)."""

from __future__ import annotations

import uuid
from typing import Any

from studio_core.compiler.companions import beside, companions_of
from studio_core.compiler.sheet_words import sheet_words
from studio_core.ir import CameraSpec, Placement, ShotIR, StoryTime
from studio_core.ir.base import EntityRef
from studio_core.ir.continuity import ContinuitySheet, Hands, Look, RoomPlan, ShotSheet


def ref(slug: str) -> EntityRef:
    return EntityRef(entity_id=uuid.uuid5(uuid.NAMESPACE_URL, slug), slug=slug)


ELISE, MAX, ROOM, KITCHEN = ref("elise"), ref("max"), ref("bedroom"), ref("kitchen")


def look(look_id: str, who: EntityRef, **over: Any) -> Look:
    return Look(look_id=look_id, entity=who, name=look_id, clothes=f"clothes of {look_id}", **over)


NIGHT = look("night", ELISE, pictured=False, shoes="bare feet.", hair="loose")
WORK = look("work", ELISE, outfit="office", jewellery="a watch on the left wrist")
SUIT = look("suit", MAX)


def episode(*shots: tuple[EntityRef, list[str]]) -> tuple[ContinuitySheet, list[ShotIR]]:
    """One line per shot: where it is, and the looks in it."""
    who = {"night": ELISE, "work": ELISE, "suit": MAX}
    made = [
        ShotIR(
            shot_id=f"ep1.sh{n:02d}",
            time=StoryTime(episode=1, scene=1, beat=1, shot=n),
            duration_s=4,
            location=place,
            description="…",
            camera=CameraSpec(framing="medium"),
            placements=[Placement(entity=who[i]) for i in looks],
        )
        for n, (place, looks) in enumerate(shots, start=1)
    ]
    sheet = ContinuitySheet(
        looks=[NIGHT, WORK, SUIT],
        rooms=[RoomPlan(place=ROOM, layout="the bed on the left, the dresser on the right.")],
        shots=[
            ShotSheet(shot_id=s.shot_id, looks=looks)
            for s, (_, looks) in zip(made, shots, strict=True)
        ],
    )
    return sheet, made


def after(n: int, sheet: ContinuitySheet, shots: list[ShotIR], **over: Any) -> list[str]:
    found = companions_of(f"ep1.sh{n:02d}", sheet, shots, 2, **over)
    return [c.shot_id for c in found]


def test_a_shot_follows_the_last_one_like_it_and_remembers_how_the_scene_began() -> None:
    sheet, shots = episode((ROOM, ["work"]), (ROOM, ["work"]), (ROOM, ["work"]), (ROOM, ["work"]))
    assert after(1, sheet, shots) == []
    assert after(2, sheet, shots) == ["ep1.sh01"]
    assert after(4, sheet, shots) == ["ep1.sh03", "ep1.sh01"]


def test_clothes_and_room_may_come_from_two_different_shots() -> None:
    sheet, shots = episode(
        (ROOM, ["night"]), (KITCHEN, ["work"]), (KITCHEN, ["suit"]), (ROOM, ["work"])
    )
    found = companions_of("ep1.sh04", sheet, shots, 2)
    assert [c.shot_id for c in found] == ["ep1.sh02", "ep1.sh01"]
    assert found[0].people == (ELISE,) and not found[0].place  # her clothes, not that kitchen
    assert found[1].place and not found[1].people  # the bedroom, not her nightgown


def test_nothing_in_common_is_no_companion() -> None:
    sheet, shots = episode((ROOM, ["night"]), (KITCHEN, ["suit"]))
    assert after(2, sheet, shots) == []


def test_only_what_is_drawn_or_coming_counts_and_the_first_shot_looks_after_itself() -> None:
    sheet, shots = episode((ROOM, ["work"]), (ROOM, ["work"]), (ROOM, ["work"]), (ROOM, ["work"]))
    assert after(4, sheet, shots, among=["ep1.sh02"]) == ["ep1.sh02"]
    assert after(1, sheet, shots, later=["ep1.sh03", "ep1.sh04"]) == ["ep1.sh03", "ep1.sh04"]
    assert after(2, sheet, shots, among=[], later=[]) == []


def test_the_sheet_says_a_shot_in_words() -> None:
    sheet, shots = episode((ROOM, ["night"]))
    line = ShotSheet(
        shot_id="ep1.sh01",
        looks=["night"],
        hands=[Hands(entity=ELISE, opens="an alarm clock in the right hand", ends="")],
        action="she presses the clock, then sits up.",
    )
    sheet = sheet.model_copy(update={"shots": [line]})
    said = sheet_words(sheet, shots[0], lambda e: e.slug.title())
    assert said is not None
    assert said.worn == ("Elise wears clothes of night; shoes: bare feet; hair: loose",)
    assert said.by_words == ("Elise",)
    assert said.opens == ("Elise's hands: an alarm clock in the right hand",) and said.ends == ()
    assert said.room == "the bed on the left, the dresser on the right"
    assert said.action == "she presses the clock, then sits up"
    assert said.held_by == {ELISE.entity_id} and said.becomes == ()
    other = sheet.model_copy(update={"shots": []})
    assert sheet_words(other, shots[0], lambda e: e.slug) is None


def test_a_change_we_see_is_said_at_the_end_of_the_shot_before() -> None:
    sheet, shots = episode((ROOM, ["night"]), (ROOM, ["work"]))
    dressed = "Elise wears clothes of work; jewellery: a watch on the left wrist"
    for change, becomes in (("shown", (dressed,)), ("ellipsis", ())):
        lines = [sheet.shots[0], sheet.shots[1].model_copy(update={"change": change})]
        told = sheet.model_copy(update={"shots": lines})
        first, last = [sheet_words(told, s, lambda e: e.slug.title()) for s in shots]
        assert first is not None and first.becomes == becomes
        assert last is not None and last.becomes == ()


def test_a_clip_is_looked_at_next_to_the_shots_that_must_follow() -> None:
    sheet, shots = episode(
        (ROOM, ["work"]), (ROOM, ["work", "suit"]), (ROOM, ["work"]), (KITCHEN, ["suit"])
    )

    def found(unit: list[str], sheet: ContinuitySheet | None) -> list[tuple[str, str, int, bool]]:
        near = beside([f"ep1.{s}" for s in unit], shots, sheet)
        return [(b.when, b.shot_id[4:], len(b.people), b.place) for b in near]

    assert found(["sh02"], sheet) == [("before", "sh01", 1, True), ("after", "sh03", 1, True)]
    assert found(["sh01", "sh02"], sheet) == [("after", "sh03", 1, True)]
    assert found(["sh04"], sheet) == []  # somebody else, somewhere else
    assert all(b.at_once for b in beside(["ep1.sh02"], shots, sheet))
    # Taken out of the film, a shot leaves its neighbours face to face.
    shorter = [s for s in shots if s.shot_id != "ep1.sh02"]
    [_, after_it] = [*beside(["ep1.sh03"], shorter, sheet), *beside(["ep1.sh01"], shorter, sheet)]
    assert after_it.shot_id == "ep1.sh03"
    # An ellipsis: the same clothes and the same room, but not the same moment.
    later = [line.model_copy(update={"change": "ellipsis"}) for line in sheet.shots]
    [_, then] = beside(["ep1.sh02"], shots, sheet.model_copy(update={"shots": later}))
    assert then.people and then.place and not then.at_once


def test_without_a_sheet_only_a_scene_must_follow() -> None:
    _, shots = episode((ROOM, ["work"]), (ROOM, ["work"]), (ROOM, ["work"]))
    third = shots[2].model_copy(update={"time": StoryTime(episode=1, scene=2, beat=1, shot=3)})
    [only] = beside(["ep1.sh02"], [*shots[:2], third], None)
    assert (only.when, only.place, only.at_once) == ("before", True, False)
