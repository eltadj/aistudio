"""M4-04: the references of a unit. Acceptance: hard constraints respected, never more than the
model takes, always the same package for the same input."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from studio_core.compiler.references import (
    PLANNER_VERSION,
    RULES_1,
    RULES_2,
    UnitMember,
    plan_references,
    seen_from,
    sources_of,
    tells_the_length,
    view_words,
)
from studio_core.config import load_lab_presets, load_production_config
from studio_core.ir import CameraSpec, DialogueLine, EntityRef, Framing, Placement, ShotIR
from studio_core.ir.generation import GenerationUnitIR, ReferenceItem, RefRole
from studio_core.ir.lab import ReferenceOverride, SpecReference
from studio_core.lab.references import Candidate, Limits, MentionedEntity
from studio_core.ledger.projections import ActiveCondition
from tests.factories import GUS, LAUNDROMAT, MIRA, RED_SOCK, ref_item, shot

CONFIG = Path(__file__).resolve().parents[2] / "config"
LAB = load_lab_presets(CONFIG).references
RULES = load_production_config(CONFIG).references
MUSE = Limits(images=20, videos=0, audios=5)
T0 = datetime(2026, 12, 1, tzinfo=UTC)
BANDAGE = ActiveCondition(condition="bandage", body_part="hand", side="left", since_pos=1)


def uid(n: int) -> uuid.UUID:
    return uuid.UUID(int=n)


def item(
    n: int,
    role: str = "view",
    *,
    yaw: int | None = None,
    anchor: bool = False,
    outfit: str | None = None,
    media: str = "image",
    lighting: str | None = None,
    tags: tuple[str, ...] = (),
    preset: str | None = None,
) -> Candidate:
    return Candidate(
        asset_id=uid(n),
        sha256=f"{n:064x}",
        media=media,  # type: ignore[arg-type]
        capsule_role=role,
        view_yaw=yaw,
        view_pitch=None,
        outfit=outfit,
        is_anchor=anchor,
        approved_at=T0 + timedelta(hours=n),
        created_at=T0 + timedelta(hours=n),
        lighting=lighting,
        tags=tags,
        preset=preset,
    )


def member(ref: EntityRef, kind: str, *items: Candidate, **state: Any) -> UnitMember:
    name = {"mira": "Mira", "gus": "Gus", "laundromat": "Laverie"}.get(ref.slug, ref.slug)
    return UnitMember(
        MentionedEntity(
            ref=ref, kind=kind, name=name, lifecycle="canonical", items=items, capsule_version=1
        ),
        **state,
    )


MIRA_ITEMS = (
    item(1, "anchor", yaw=0, anchor=True),
    item(2, yaw=-45),
    item(3, yaw=45),
    item(4, yaw=180),
    item(5, "expression"),
    item(6, "detail", tags=("Bandage main gauche",)),
    item(7, "negative", yaw=0),
    item(8, "voice", media="audio"),
    item(9, "anchor", yaw=0, anchor=True, outfit="pyjama"),
    item(10, yaw=-40, outfit="pyjama"),
)
GUS_ITEMS = (
    item(21, "anchor", yaw=0, anchor=True),
    item(22, yaw=-90),
    item(23, "voice", media="audio"),
)
SOCK_ITEMS = (item(31, "anchor", anchor=True), item(32))
PLACE_ITEMS = (
    item(41, "anchor", anchor=True),
    item(42, "plate", lighting="day"),
    item(43, "plate", lighting="night"),
    item(44, "plate"),
)


def everybody(**mira: Any) -> dict[uuid.UUID, UnitMember]:
    return {
        MIRA.entity_id: member(MIRA, "character", *MIRA_ITEMS, **mira),
        GUS.entity_id: member(GUS, "creature", *GUS_ITEMS),
        RED_SOCK.entity_id: member(RED_SOCK, "prop", *SOCK_ITEMS),
        LAUNDROMAT.entity_id: member(LAUNDROMAT, "location", *PLACE_ITEMS),
    }


def seen(
    n: int,
    *who: EntityRef,
    yaw: float = 0,
    seconds: float = 4,
    facing: str = "camera",
    **changes: Any,
) -> ShotIR:
    return shot(n, duration_s=seconds).model_copy(
        update={
            "camera": CameraSpec(framing=Framing.MS, yaw_deg=yaw),
            "placements": [Placement(entity=e, facing=facing) for e in who],  # type: ignore[arg-type]
            "dialogue": [],
            **changes,
        }
    )


def unit(*shots: ShotIR) -> GenerationUnitIR:
    return GenerationUnitIR(
        unit_id="ep14.uA",
        shot_ids=[s.shot_id for s in shots],
        duration_s=max(4, round(sum(s.duration_s for s in shots))),
        aspect="9:16",
        shots=list(shots),
    )


def plan(
    u: GenerationUnitIR, members: dict[uuid.UUID, UnitMember] | None = None, **kwargs: Any
) -> Any:
    options: dict[str, Any] = {"time_of_day": "night", "limits": MUSE, **kwargs}
    return plan_references(
        u, everybody() if members is None else members, config=LAB, rules=RULES, **options
    )


def numbers(result: Any, *, media: str = "image") -> list[int]:
    return [r.item.asset_id.int for r in result.references if r.item.media == media]


def codes(result: Any) -> list[str]:
    return [p.code for p in result.problems]


def test_hard_constraints_come_in_the_order_of_the_plan() -> None:
    u = unit(
        seen(1, GUS, seconds=3),
        seen(2, GUS, MIRA, RED_SOCK, seconds=5, yaw=-30),
        seen(3, MIRA, seconds=6),
    )
    result = plan(u, everybody(conditions=(BANDAGE,)))
    first = result.references[:8]
    assert [r.item.asset_id.int for r in first] == [
        1,  # Mira is on screen the longest: her face
        2,  # her view closest to the camera
        6,  # her bandage
        21,  # Gus
        22,
        31,  # the sock
        43,  # the laundromat by night
        44,  # then a plate that says no hour, never the one of the day
    ]
    assert [r.item.role for r in first] == [
        RefRole.IDENTITY,
        RefRole.IDENTITY,
        RefRole.DETAIL,
        RefRole.IDENTITY,
        RefRole.IDENTITY,
        RefRole.PROP,
        RefRole.LOCATION_PLATE,
        RefRole.LOCATION_PLATE,
    ]
    assert [(r.item.label, r.item.reason) for r in first[:3]] == [
        ("Mira, front anchor", "référence officielle de face · capsule v1"),
        ("Mira, three-quarter left view", "vue la plus proche de la caméra · capsule v1"),
        ("Mira, detail: bandage", "détail visible : bandage · capsule v1"),
    ]
    assert (first[6].item.label, first[6].item.reason) == (
        "Laverie, night light",
        "plaque du lieu, lumière de nuit · capsule v1",
    )
    assert {r.source for r in result.references} == {"auto"}
    assert {r.scope for r in result.references} == {"canonical"}
    assert result.problems == []
    assert result.package.planner_version == PLANNER_VERSION
    # Never a counter-example, the light of another hour, or a second outfit.
    assert not {7, 42, 9, 10} & set(numbers(result))
    assert len({r.item.asset_id for r in result.references}) == len(result.references)


def test_the_complement_leaves_a_margin_and_no_detail_out_of_its_time() -> None:
    result = plan(unit(seen(1, MIRA)))
    assert 6 not in numbers(result)  # no bandage at that time
    assert set(numbers(result)) == {1, 2, 3, 5, 41, 43, 44}  # her quota, then the place
    # The quota per person holds as soon as two of them share the request.
    both = plan(unit(seen(1, MIRA, GUS)))
    assert sum(n < 20 for n in numbers(both)) == LAB.quota["character"]
    small = plan(unit(seen(1, MIRA)), limits=Limits(images=6, videos=0, audios=0))
    assert len(numbers(small)) == 6 - LAB.margin


def test_never_more_than_the_model_takes() -> None:
    crowd = unit(seen(1, MIRA, GUS, RED_SOCK))
    tight = plan(crowd, limits=Limits(images=3, videos=0, audios=1))
    assert len(numbers(tight)) == 3
    assert 1 in numbers(tight) and 21 in numbers(tight)  # everybody keeps a face
    assert "dropped" in codes(tight) and tight.package.dropped
    assert not tight.blocking
    none = plan(crowd, limits=Limits(images=0, videos=0, audios=0))
    assert none.references == []


def test_the_outfit_is_the_one_of_the_ledger() -> None:
    dressed = plan(unit(seen(1, MIRA)), everybody(outfit="pyjama"))
    assert numbers(dressed)[:2] == [9, 10]
    assert not {1, 2, 3, 4} & set(numbers(dressed))  # her usual clothes, whole
    assert "no_outfit_image" not in codes(dressed)
    # Without an image of it, her usual look and a warning: the text says what she wears.
    unknown = plan(unit(seen(1, MIRA)), everybody(outfit="diving-suit"))
    assert numbers(unknown)[:2] == [1, 2]
    (warning,) = [p for p in unknown.problems if p.code == "no_outfit_image"]
    assert "« diving suit »" in warning.message and not warning.blocking


def test_the_view_follows_the_camera_and_where_they_look() -> None:
    def second(*shots: ShotIR) -> int:
        return numbers(plan(unit(*shots)))[1]

    assert second(seen(1, MIRA, yaw=50)) == 3
    assert second(seen(1, MIRA, yaw=-50)) == 2
    assert second(seen(1, MIRA, facing="away")) == 4
    # Two cameras: the nearest to either, then to the one on screen the longest.
    assert second(seen(1, MIRA, yaw=170, seconds=2), seen(2, MIRA, yaw=45, seconds=3)) == 3
    there = seen(1, MIRA, yaw=-30, facing="left")
    assert seen_from(there, there.placements[0]) == -120
    assert (
        seen_from(seen(1, MIRA, yaw=100, facing="right"), Placement(entity=MIRA, facing="right"))
        == -170
    )


def test_a_place_without_a_plate_of_the_hour_gives_its_official_image() -> None:
    members = everybody()
    members[LAUNDROMAT.entity_id] = member(
        LAUNDROMAT, "location", item(41, "anchor", anchor=True), item(42, "plate", lighting="day")
    )
    night = plan(unit(seen(1, MIRA)), members)
    assert [n for n in numbers(night) if n > 40] == [41]
    day = plan(unit(seen(1, MIRA)), members, time_of_day="day")
    assert [n for n in numbers(day) if n > 40] == [42, 41]
    dawn = plan(unit(seen(1, MIRA)), members, time_of_day="dawn")
    assert [n for n in numbers(dawn) if n > 40] == [42, 41]  # a morning is lit like the day
    dusk = plan(unit(seen(1, MIRA)), members, time_of_day="dusk")
    assert [n for n in numbers(dusk) if n > 40] == [41]


def test_a_voice_per_speaker_even_out_of_the_frame() -> None:
    def says(n: int, *who: EntityRef) -> ShotIR:
        lines = [DialogueLine(line_id=f"l{i}", speaker=w, text="Oh!") for i, w in enumerate(who)]
        return seen(n, MIRA, dialogue=lines)

    result = plan(unit(says(1, GUS, MIRA), says(2, GUS)))
    assert numbers(result, media="audio") == [23, 8]
    assert [r.item.role for r in result.references if r.item.media == "audio"] == [
        RefRole.VOICE
    ] * 2
    one = plan(unit(says(1, GUS, MIRA)), limits=replace(MUSE, audios=1))
    assert numbers(one, media="audio") == [23]
    assert codes(one) == ["no_voice_room"]
    mute = everybody()
    mute[GUS.entity_id] = member(GUS, "creature", *GUS_ITEMS[:2])
    [early] = plan(unit(says(1, GUS)), mute).problems  # the storyboard has not said it yet
    assert (early.code, early.blocking) == ("no_voice", False)
    assert "ses clips garderont sa voix du storyboard" in early.message
    [never] = plan(unit(says(1, GUS)), mute, said={}).problems
    assert "le modèle en inventera une" in never.message
    assert numbers(plan(unit(seen(1, MIRA))), media="audio") == []


def test_the_last_frame_and_the_style_come_after_the_place() -> None:
    frame = SpecReference(
        item=ref_item("image", 7).model_copy(update={"role": RefRole.CONTINUITY}),
        source="auto",
        scope="temporary",
    )
    style = SpecReference(
        item=ref_item("image", 8).model_copy(update={"role": RefRole.STYLE, "entity": None}),
        source="auto",
        scope="approved",
    )
    result = plan(unit(seen(1, MIRA)), previous=frame, style=[style])
    roles = [r.item.role for r in result.references]
    assert roles[4:6] == [RefRole.CONTINUITY, RefRole.STYLE]


# ------------------------------------------------------------------ opening on the key images
def key_image(n: int) -> SpecReference:
    """The storyboard's image of shot `n`."""
    return SpecReference(
        item=ref_item("image", 200 + n).model_copy(
            update={
                "asset_id": uid(200 + n),
                "role": RefRole.KEYFRAME,
                "entity": None,
                "label": f"storyboard of ep14.sh{n:02d}",
            }
        ),
        source="auto",
        scope="temporary",
    )


def previous_frame() -> SpecReference:
    item = ref_item("image", 7).model_copy(
        update={"asset_id": uid(300), "role": RefRole.CONTINUITY, "entity": None}
    )
    return SpecReference(item=item, source="auto", scope="temporary")


def says_it(shot_: ShotIR, *speakers: EntityRef) -> ShotIR:
    lines = [DialogueLine(line_id=f"l{n}", speaker=s, text="Oh!") for n, s in enumerate(speakers)]
    return shot_.model_copy(update={"dialogue": lines})


def test_a_shot_is_sent_its_key_image_and_nothing_else_to_look_at() -> None:
    """ST-37 and ST-43: whoever is in it is drawn there already, in their set. The voice of whoever
    speaks goes along; no other image does."""
    one = unit(seen(1, MIRA, GUS, RED_SOCK))
    result = plan(one, sketches=[key_image(1)])
    assert numbers(result) == [201] and result.problems == []
    both = plan(unit(says_it(seen(1, MIRA, GUS), MIRA, GUS)), sketches=[key_image(1)])
    assert numbers(both) == [201] and numbers(both, media="audio") == [8, 23]
    assert both.problems == []
    # Several shots in one clip, as those filmed before had: their key images.
    group = unit(seen(1, MIRA), says_it(seen(2, GUS), GUS))
    sent = plan(group, sketches=[key_image(1), key_image(2)])
    assert numbers(sent) == [201, 202] and numbers(sent, media="audio") == [23]
    # The clip it carries on from comes first: that is where it starts.
    carried = plan(one, sketches=[key_image(1)], previous=previous_frame())
    assert numbers(carried) == [300, 201]
    # Whoever has no voice still speaks, and the person is told.
    mute = everybody()
    mute[GUS.entity_id] = member(GUS, "creature", *GUS_ITEMS[:2])
    assert codes(plan(unit(says_it(seen(1, GUS), GUS)), mute, sketches=[key_image(1)])) == [
        "no_voice"
    ]


def test_whoever_has_no_voice_keeps_the_one_of_the_storyboard() -> None:
    """Each shot being a clip, a voice left to the model would change at every shot."""
    mute = everybody()
    mute[GUS.entity_id] = member(GUS, "creature", *GUS_ITEMS[:2])
    line = ref_item("audio", 9).model_copy(
        update={"asset_id": uid(400), "role": RefRole.VOICE, "entity": GUS}
    )
    heard = {
        eid: SpecReference(item=line, source="auto", scope="temporary")
        for eid in (GUS.entity_id, MIRA.entity_id)
    }
    both = unit(says_it(seen(1, MIRA, GUS), MIRA, GUS))
    result = plan(both, mute, sketches=[key_image(1)], said=heard)
    assert numbers(result, media="audio") == [8, 400]  # Mira has her own
    assert codes(result) == ["storyboard_voice"] and not result.blocking
    # Their own voice once they have one; a model that takes no voice says so.
    chosen = plan(both, sketches=[key_image(1)], said=heard)
    assert numbers(chosen, media="audio") == [8, 23] and chosen.problems == []
    deaf = plan(both, mute, sketches=[key_image(1)], said=heard, limits=replace(MUSE, audios=0))
    assert set(codes(deaf)) == {"no_voice_room"}


def test_without_its_key_image_a_shot_needs_the_usual_references() -> None:
    one = unit(seen(1, MIRA, GUS))
    usual = numbers(plan(one))
    bare = [ReferenceOverride(op="remove", target_asset_id=uid(201))]
    assert numbers(plan(one, sketches=[key_image(1)], overrides=bare)) == usual
    # A clip takes the frame of an image sent alone: one of another shape is not sent alone.
    assert numbers(plan(one, sketches=[key_image(1)], framed=False)) == [201, *usual]
    # One shot of the clip has none: the key image there is comes first, then everybody.
    two = unit(seen(1, MIRA), seen(2, GUS))
    half = numbers(plan(two, sketches=[key_image(1)]))
    assert half == [201, *numbers(plan(two))]
    # Nothing pushes a key image out, even where there is little room.
    tight = Limits(images=3, videos=0, audios=0)
    assert numbers(plan(two, sketches=[key_image(1)], limits=tight)) == [201, 1, 21]


def test_without_its_key_image_a_shot_takes_people_drawn_in_a_set() -> None:
    """ST-41: the portraits on a plain background stay behind, but for the official image."""
    lived = (
        *MIRA_ITEMS,
        item(11, yaw=40, preset="in_set.outdoors"),
        item(12, preset="in_set.free"),
    )
    members = {**everybody(), MIRA.entity_id: member(MIRA, "character", *lived)}
    u = unit(seen(1, MIRA, yaw=45))
    clip = plan(u, members)
    of_mira = [r for r in clip.references if r.item.entity == MIRA and r.item.media == "image"]
    assert [r.item.asset_id for r in of_mira] == [uid(1), uid(11), uid(12)]
    assert of_mira[1].item.label == "Mira, three-quarter right view, in a set"
    # The images of the storyboard, and the clips filmed before, choose as they did.
    before = numbers(plan(u, members, planner_version=RULES_1))
    assert before[:2] == [1, 3]
    # Nothing in a set shows them from there: the plain view is still sent.
    behind = numbers(plan(unit(seen(1, MIRA, yaw=180)), members))
    assert behind[:2] == [1, 4]


def test_what_a_person_added_goes_along_unless_it_was_drawn() -> None:
    """A reference changed before the storyboard is in the drawing: sent again on its plain
    background, it would have the model put the shot together."""
    one = unit(says_it(seen(1, MIRA), MIRA))
    sketch = [key_image(1)]
    changed = [
        ReferenceOverride(op="add", item=manual(99)),
        ReferenceOverride(op="replace", target_asset_id=uid(1), item=manual(98)),
        ReferenceOverride(op="remove", target_asset_id=uid(43)),
    ]
    drawn = plan(one, sketches=sketch, overrides=changed, drawn_from=frozenset({uid(98), uid(99)}))
    assert numbers(drawn) == [201] and numbers(drawn, media="audio") == [8]
    since = plan(one, sketches=sketch, overrides=changed, drawn_from=frozenset({uid(98)}))
    assert numbers(since) == [201, 99]
    assert since.references[-1].source == "manual"


def test_a_clip_filmed_before_keeps_its_request() -> None:
    """In rules-1 the key images came last and gave the framing only."""
    u = unit(seen(1, MIRA))
    told = (RULES_1, RULES_2, "learned-1:few", "learned-2:few", "learned-3:few", PLANNER_VERSION)
    assert [v for v in told if tells_the_length(v)] == ["learned-3:few", PLANNER_VERSION]  # TM-05
    for version in (RULES_1, "learned-1:few"):
        old = plan(u, sketches=[key_image(1)], planner_version=version)
        assert 201 in numbers(old) and numbers(old)[0] == 1
        hard = numbers(plan(u, planner_version=version))
        assert [n for n in numbers(old) if n != 201] == hard[: len(numbers(old)) - 1]
    # Nothing is left to choose: what the studio learned of it does not count for that clip.
    # How it is told its length is kept: a clip filmed before that says what it said.
    for version, kept in (
        ("learned-3:few", PLANNER_VERSION),
        ("learned-2:few", RULES_2),
        (RULES_2, RULES_2),
    ):
        new = plan(u, sketches=[key_image(1)], planner_version=version)
        assert numbers(new) == [201] and new.planner_version == kept


def test_what_is_missing_is_said() -> None:
    bare = {
        MIRA.entity_id: member(MIRA, "character", conditions=(BANDAGE,)),
        GUS.entity_id: member(GUS, "creature", item(22, yaw=0), conditions=(BANDAGE,)),
        RED_SOCK.entity_id: member(RED_SOCK, "prop"),
        LAUNDROMAT.entity_id: member(LAUNDROMAT, "location"),
    }
    result = plan(unit(seen(1, MIRA, GUS, RED_SOCK)), bare)
    assert codes(result) == [
        "no_references",
        "no_anchor",
        "no_detail",
        "no_references",
        "no_references",
    ]
    assert not result.blocking


def test_the_same_input_gives_the_same_package() -> None:
    u = unit(seen(1, MIRA, GUS, RED_SOCK, yaw=20), seen(2, GUS, yaw=-60))
    members = everybody(conditions=(BANDAGE,))
    shuffled = {
        k: replace(m, entity=replace(m.entity, items=tuple(reversed(m.entity.items))))
        for k, m in reversed(members.items())
    }
    assert plan(u, members).package == plan(u, shuffled).package


# ------------------------------------------------------------------ what a person changes
def manual(n: int, role: RefRole = RefRole.IDENTITY) -> ReferenceItem:
    return ReferenceItem(
        asset_id=uid(n),
        sha256=f"{n:064x}",
        media="image",
        role=role,
        entity=MIRA,
        label="Mira, mine",
        reason="ajoutée à la main",
    )


def test_overrides_apply_last_and_say_who_chose() -> None:
    u = unit(seen(1, MIRA))
    overrides = [
        ReferenceOverride(op="pin", item=manual(1)),
        ReferenceOverride(op="add", item=manual(99)),
        ReferenceOverride(op="replace", target_asset_id=uid(2), item=manual(98)),
        ReferenceOverride(op="remove", target_asset_id=uid(43)),
    ]
    scopes: dict[uuid.UUID, Any] = {uid(99): "approved", uid(1): "canonical"}
    result = plan(u, overrides=overrides, scopes=scopes)
    by_number = {r.item.asset_id.int: r for r in result.references}
    assert numbers(result)[:2] == [1, 98] and numbers(result)[-1] == 99
    assert 43 not in by_number and 2 not in by_number
    assert (by_number[1].source, by_number[98].source, by_number[99].source) == (
        "pinned",
        "manual",
        "manual",
    )
    assert (by_number[99].scope, by_number[98].scope) == ("approved", "temporary")
    # What is stored tells the same story.
    stored = sources_of(result.package, overrides, {**scopes, uid(98): "temporary"})
    assert [(r.item.asset_id, r.source) for r in stored] == [
        (r.item.asset_id, r.source) for r in result.references
    ]


def test_an_override_never_breaks_the_limit_of_the_model() -> None:
    limits = Limits(images=6, videos=0, audios=0)
    added = [ReferenceOverride(op="add", item=manual(100 + n)) for n in range(2)]
    fine = plan(unit(seen(1, MIRA)), limits=limits, overrides=added)
    assert len(numbers(fine)) == 6 and not fine.blocking  # the margin is for the person
    over = plan(
        unit(seen(1, MIRA)),
        limits=limits,
        overrides=[*added, ReferenceOverride(op="add", item=manual(110))],
    )
    assert over.blocking and codes(over)[-1] == "over_limit"


def test_an_override_about_an_image_no_longer_proposed_is_forgotten() -> None:
    gone = [
        ReferenceOverride(op="remove", target_asset_id=uid(500)),
        ReferenceOverride(op="replace", target_asset_id=uid(501), item=manual(98)),
    ]
    result = plan(unit(seen(1, MIRA)), overrides=gone)
    assert numbers(result)[:-1] == numbers(plan(unit(seen(1, MIRA))))
    assert result.references[-1].source == "manual"


@pytest.mark.parametrize(
    ("yaw", "words"),
    [
        (0, "front view"),
        (-45, "three-quarter left view"),
        (90, "right profile"),
        (-135, "three-quarter back view, left side"),
        (180, "back view"),
        (None, "reference"),
    ],
)
def test_angles_in_words(yaw: int | None, words: str) -> None:
    assert view_words(yaw) == words
