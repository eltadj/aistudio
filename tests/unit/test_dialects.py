"""M3-04 and M4-05: prompt dialects (compiler/dialects) and `emit`. Acceptance: snapshots;
every @ImageN has its media; both Muse back ends build the spec."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import SecretStr

from studio_core.compiler.contracts import derive_contracts
from studio_core.compiler.dialects import (
    UnitWords,
    companion_words,
    render_prompt,
    sketch_label,
    timeline,
)
from studio_core.compiler.emit import emit, tagged
from studio_core.config import load_lab_presets
from studio_core.errors import ConfigError
from studio_core.ir import (
    CameraSpec,
    DialogueLine,
    Framing,
    Placement,
    Predicate,
    ShotContract,
    ShotIR,
)
from studio_core.ir.continuity import ContinuitySheet, Hands, Look, RoomPlan, ShotSheet
from studio_core.ir.generation import GenerationUnitIR, ReferenceItem, RefRole
from studio_core.ir.lab import SpecReference
from studio_core.ledger.projections import ActiveCondition, EntityState, WorldState
from studio_core.providers.fal_muse import FalMuseVideoBackend
from studio_core.providers.meta_muse_video import MetaMuseVideoBackend
from studio_core.providers.registry import load_capabilities
from tests.factories import GUS, LAUNDROMAT, MIRA, RED_SOCK, asset_uuid, resolve, shot
from tests.factories import generation_unit as unit
from tests.snapshots import assert_snapshot

CONFIG = Path(__file__).resolve().parents[2] / "config"
REGISTRY = load_capabilities(CONFIG)
LAB = load_lab_presets(CONFIG).references  # the words the Lab and the episodes share


def reference(media: str, i: int, role: RefRole, entity=MIRA) -> SpecReference:  # type: ignore[no-untyped-def]
    return SpecReference(
        item=ReferenceItem(
            asset_id=asset_uuid(media, i),
            sha256=f"{i:064x}",
            media=media,  # type: ignore[arg-type]
            role=role,
            entity=entity,
            label=f"{media}-{i}",
            reason="test",
        ),
        source="auto",
        scope="canonical",
    )


def refs() -> list[SpecReference]:
    return [
        reference("image", 0, RefRole.IDENTITY),
        reference("image", 1, RefRole.LOCATION_PLATE, LAUNDROMAT),
        reference("image", 2, RefRole.STYLE, None),
        reference("audio", 0, RefRole.VOICE),
    ]


def scene() -> GenerationUnitIR:
    """Two shots of one clip: Mira, bandaged and in her raincoat, then Gus with her."""
    bandage = ActiveCondition(condition="bandage", body_part="hand", side="left", since_pos=1)
    wet = ActiveCondition(condition="wet", since_pos=1)

    def world(pos: int) -> WorldState:
        later = pos == second.time.pos
        mira = EntityState(
            entity_id=MIRA.entity_id,
            exists=True,
            kind="character",
            slug="mira",
            outfit="yellow-raincoat",
            conditions=(bandage, wet) if later else (bandage,),
        )
        sock = EntityState(
            entity_id=RED_SOCK.entity_id,
            exists=True,
            kind="prop",
            slug="red-sock",
            holder_id=GUS.entity_id,
        )
        return WorldState(entities={MIRA.entity_id: mira, RED_SOCK.entity_id: sock})

    def made(n: int, seconds: float, **changes: object) -> ShotIR:
        return shot(n, duration_s=seconds).model_copy(
            update={"contract": ShotContract(), "dialogue": [], **changes}
        )

    first = made(1, 4, intent="She is not sure yet.")
    second = made(
        2,
        6.5,
        description="Gus offers the sock to Mira.",
        intent="",
        camera=CameraSpec(framing=Framing.WS, yaw_deg=100, pitch_deg=-20),
        placements=[
            Placement(entity=GUS, facing="right", action="holds out the sock"),
            Placement(entity=RED_SOCK),
            Placement(entity=MIRA, facing="away"),
        ],
        dialogue=[
            DialogueLine(line_id="l1", speaker=MIRA, text="C'est elle !", delivery="whispered"),
            DialogueLine(line_id="l2", speaker=GUS, text="Blorp."),
        ],
    )
    shots = derive_contracts([first, second], world)
    return GenerationUnitIR(
        unit_id="ep14.uB",
        shot_ids=[s.shot_id for s in shots],
        duration_s=11,
        aspect="9:16",
        shots=shots,
        previous_unit_id="ep14.uA",
    )


WORDS = UnitWords(
    names={MIRA.entity_id: "Mira", GUS.entity_id: "Gus", LAUNDROMAT.entity_id: "Laverie Lunaire"},
    looks={GUS.entity_id: "a round blue slime with two eyes"},
    things={"yellow-raincoat": "the yellow raincoat", "red-sock": "the red sock"},
    light="night",
    weather="rain on the windows",
    style="Soft watercolour, thick outlines.",
    several="Mira and Gus are different people.",
    one_drawing=LAB.one_drawing,
    sharp_set=LAB.sharp_set,
)


def cast_refs() -> list[SpecReference]:
    return [
        reference("image", 0, RefRole.IDENTITY),
        reference("image", 1, RefRole.DETAIL),
        reference("image", 2, RefRole.PROP, RED_SOCK),
        reference("image", 3, RefRole.LOCATION_PLATE, LAUNDROMAT),
        reference("image", 4, RefRole.CONTINUITY, None),
        reference("image", 5, RefRole.STYLE, None),
        reference("audio", 0, RefRole.VOICE, GUS),
    ]


def test_muse_video_dialect_snapshot() -> None:
    text = render_prompt("muse_video", unit(), tagged(refs()))
    lines = text.splitlines()
    assert lines[0] == "Shot 1, 0-2s: medium close-up, three-quarter left view, slow push-in."
    assert "Mira @Image1 raises the scarf." in text
    assert "Mira: bandage on the left hand." in text
    assert "Setting: Laundromat @Image2." in text
    assert 'Mira, voice @Audio1: "That\'s the sock!"' in text
    assert lines[-1].startswith("Keep every character exactly as in their reference images.")
    assert all(line == line.strip() and "  " not in line for line in lines)
    assert_snapshot("dialects/muse_video", {"prompt": text})


def test_a_scene_says_what_the_canon_wants_seen() -> None:
    text = render_prompt("muse_video", scene(), tagged(cast_refs()), WORDS)
    assert text.splitlines()[0] == (
        "Start exactly from the frame @Image5 and carry the movement on."
    )
    assert "Mira: wearing the yellow raincoat, bandage on the left hand." in text
    assert "Mira: wearing the yellow raincoat, bandage on the left hand, wet." in text
    assert "Gus: holding the red sock." in text
    # Gus has no image: his look in words. The sock has one.
    assert "Gus (a round blue slime with two eyes) holds out the sock, facing right." in text
    assert "Red Sock @Image3." in text and "Mira @Image1 @Image2, facing away" in text
    assert "wide shot, right profile, high angle." in text
    assert "Setting: Laverie Lunaire @Image4, night, rain on the windows." in text
    assert 'Mira, whispered: "C\'est elle !"' in text and 'Gus, voice @Audio1: "Blorp."' in text
    assert "Soft watercolour" in text and "different people" in text
    assert_snapshot("dialects/muse_video_scene", {"prompt": text})


def test_a_look_is_said_once_while_it_holds() -> None:
    first, second = timeline(unit())
    assert (first.looks, second.looks) == (("Mira: bandage on the left hand",), ())
    healed = unit()
    healed = healed.model_copy(
        update={
            "shots": [
                healed.shots[0],
                healed.shots[1].model_copy(update={"contract": ShotContract()}),
            ]
        }
    )
    assert timeline(healed)[1].looks == ("Mira: back to their usual look",)


def test_a_scene_says_who_stands_on_which_side() -> None:
    """M9-03: the camera of the stage sees them in this order; the model is told the same."""
    made = scene()
    sides = ShotContract(
        pre=[
            Predicate(predicate_id="l1", kind="left_of", subject=GUS, value="mira"),
            Predicate(predicate_id="l2", kind="left_of", subject=GUS, value="gone"),
        ]
    )
    second = made.shots[1].model_copy(update={"contract": sides})
    made = made.model_copy(update={"shots": [made.shots[0], second]})
    text = render_prompt("muse_video", made, tagged(cast_refs()), WORDS)
    said = "When the shot opens, as the viewer sees it: Gus is to the left of Mira."
    assert text.count("as the viewer sees it") == 1 and said in text
    assert text.index("Shot 2") < text.index(said)
    # The key image says it too; it has no opening, it is one moment.
    still = render_prompt("still", made, tagged(cast_refs()), WORDS)
    assert "As the viewer sees it: Gus is to the left of Mira." in still


def test_the_sheet_says_what_stays_the_same() -> None:
    """ST-45: clothes head to toe, hands, furniture and light, the same words in every shot."""
    made = scene()
    look = {"clothes": "a yellow raincoat over a grey dress", "shoes": "green boots."}
    line = ShotSheet(
        shot_id=made.shot_ids[0],
        looks=["mira"],
        hands=[Hands(entity=MIRA, opens="the red sock in the right hand", ends="both empty")],
        things="the red sock, one basket on the floor",
        light="neon light from above, dark outside",
        behind="two machines on the left, the door on the right",
        action="opens the drum with the left hand, then drops the sock in",
    )
    sheet = ContinuitySheet(
        looks=[Look(look_id="mira", entity=MIRA, name="Ciré", pictured=False, **look)],
        rooms=[RoomPlan(place=LAUNDROMAT, layout="four machines along the left wall")],
        shots=[line],
    )
    words = replace(WORDS, sheet=sheet)
    still = render_prompt("still", made, tagged(cast_refs()), words)
    clip = render_prompt("muse_video", made, tagged(cast_refs()), replace(words, opens=True))
    frames = companion_words([("@Image4", ["Mira", "Gus"], True), ("@Image5", [], True)])
    assert_snapshot("dialects/continuity", {"still": still, "clip": clip, "frames": frames})
    first, second = still.split("One frame of an animated film")[1:]
    # The sheet says it instead; the second shot has no line there.
    assert "wearing the yellow raincoat" not in first and "wearing the yellow raincoat" in second
    rest = render_prompt("muse_video", made, tagged(cast_refs()), replace(words, carries_on=True))
    assert "The gestures happen once" not in rest and "Nothing appears" in rest


def key_image(n: int) -> SpecReference:
    made = reference("image", 20 + n, RefRole.KEYFRAME, None)
    label = sketch_label(scene().shot_ids[n - 1])
    return made.model_copy(update={"item": made.item.model_copy(update={"label": label})})


def test_the_shots_open_on_their_key_images() -> None:
    """ST-37: the pictures a person validated say what everything looks like, and the images on a
    plain background only what those do not show."""
    opens = replace(WORDS, opens=True)
    sent = [r for r in cast_refs() if r.item.role is not RefRole.CONTINUITY]
    text = render_prompt("muse_video", scene(), tagged([key_image(1), key_image(2), *sent]), opens)
    assert "Open exactly on @Image1: this very picture, with its people, its set" in text
    assert "This shot opens exactly on @Image2: this very picture" in text
    assert "never take their background or its light" in text
    assert "exactly as in their reference images" not in text
    assert_snapshot("dialects/muse_video_key_images", {"prompt": text})
    # It carries on from the clip before: that frame is where it starts.
    carried = render_prompt("muse_video", scene(), tagged([*cast_refs(), key_image(1)]), opens)
    assert carried.startswith("Start exactly from the frame @Image5 and carry the movement on.")
    assert "Compose it as in @Image7: same framing, same poses, same people, same set" in carried
    # A clip filmed before says what it said.
    before = render_prompt("muse_video", scene(), tagged([*sent, key_image(1)]), WORDS)
    assert "Compose it as in @Image6: same framing, same poses. What everybody looks" in before
    assert "Keep every character exactly as in their reference images. No captions" in before
    # No key image yet: made from references, but as one picture (ST-39).
    text = render_prompt("muse_video", scene(), tagged(sent), opens)
    assert text.endswith(f"{LAB.one_drawing} {LAB.sharp_set} No captions, no written text.")


def test_a_shot_alone_starts_from_its_key_image() -> None:
    made = scene()
    alone = made.model_copy(
        update={"shots": made.shots[:1], "shot_ids": made.shot_ids[:1], "duration_s": 4}
    )
    model = REGISTRY.get("fal.muse-video-2")
    words = replace(WORDS, several="", opens=True)
    spec = emit(alone, [key_image(1)], model, planner_version="rules-2", words=words)
    assert_snapshot("dialects/muse_video_first_image", {"prompt": spec.prompt})
    backend = FalMuseVideoBackend(model, api_key=SecretStr("k"))
    sent = backend.build(spec, resolve(spec)).body
    assert str(sent["endpoint"]).endswith("/image-to-video")
    said = str(sent["input"]["prompt"])  # type: ignore[index]
    assert "Open exactly on the image: this very picture" in said and "@Image" not in said
    assert "People, set and drawing stay as in this first picture until the last image." in said
    assert "One single shot, no cut." in said and "The set stays sharp, never blurred." in said


def test_a_clip_is_told_how_long_it_really_is() -> None:
    """TM-05: a shot of 2.5 s is filmed in a clip of 4 s. What is left is the margin of the edit,
    not half of the gesture."""
    made = scene()
    alone = made.model_copy(
        update={
            "shots": [made.shots[0].model_copy(update={"duration_s": 2.5})],
            "shot_ids": made.shot_ids[:1],
            "duration_s": 4,
        }
    )
    now = replace(WORDS, several="", opens=True, settle_s=0.5)
    sent = tagged([key_image(1)])
    text = render_prompt("muse_video", alone, sent, now)
    assert text.startswith("Shot 1, 0-4s: ")
    assert "All of this is over by 2.5s. From there to 4s nothing new starts" in text
    assert "Shot 1: 4 seconds, " in render_prompt("seedance", alone, sent, now)
    # A shot as long as its clip still leaves something to cut in.
    tight = alone.model_copy(
        update={"shots": [alone.shots[0].model_copy(update={"duration_s": 4.0})]}
    )
    assert "All of this is over by 3.5s." in render_prompt("muse_video", tight, sent, now)
    # What is left of a clip is only told its length; a clip filmed before says what it said.
    rest = render_prompt("muse_video", alone, sent, replace(now, carries_on=True))
    assert rest.startswith("Shot 1, 0-4s: ") and "All of this is over" not in rest
    before = render_prompt("muse_video", alone, sent, replace(now, settle_s=None))
    assert before.startswith("Shot 1, 0-2.5s: ") and "All of this is over" not in before
    # Somebody speaks: the last word is said by then too. Only the last shot has the margin.
    both = render_prompt("muse_video", scene(), sent, now)
    assert both.count("All of this is over by") == 1
    assert "s, the last word said. From there to" in both


def test_a_shot_where_somebody_speaks_is_told_so_and_nothing_else_is_shown() -> None:
    """ST-43: the words that gave the clip the creator picked, on the key image and the voices."""
    made = scene()
    alone = made.model_copy(
        update={"shots": made.shots[1:], "shot_ids": made.shot_ids[1:], "duration_s": 7}
    )
    voices = [r for r in cast_refs() if r.item.media == "audio"]
    both = frozenset({MIRA.entity_id, GUS.entity_id})
    words = replace(WORDS, several="", people=both, opens=True)
    model = REGISTRY.get("fal.muse-video-2")
    spec = emit(alone, [key_image(2), *voices], model, planner_version="rules-2", words=words)
    assert_snapshot("dialects/muse_video_first_image_and_voice", {"prompt": spec.prompt})
    assert "The lips of whoever speaks follow every word." in spec.prompt
    assert "Whoever listens keeps their mouth closed." in spec.prompt
    assert "stay as in this first picture until the last image" in spec.prompt
    assert "off screen" not in spec.prompt
    sent = FalMuseVideoBackend(model, api_key=SecretStr("k")).build(spec, resolve(spec)).body
    assert str(sent["endpoint"]).endswith("/reference-to-video")
    given = sent["input"]
    assert isinstance(given, dict)
    assert len(given["reference_image_urls"]) == len(given["reference_audio_urls"]) == 1

    # Heard, not seen: no lips to follow, and nobody on screen says it.
    shot_2 = alone.shots[0]
    sock = shot_2.model_copy(
        update={"placements": [shot_2.placements[1]], "dialogue": shot_2.dialogue[:1]}
    )
    heard = alone.model_copy(update={"shots": [sock]})
    text = render_prompt("muse_video", heard, tagged([key_image(2)]), words)
    assert 'Mira, off screen, whispered: "' in text
    assert "lips" not in text and "listens" not in text
    # In a clip that carries on from another, both images are whole ones.
    frame = [r for r in cast_refs() if r.item.role is RefRole.CONTINUITY]
    text = render_prompt("muse_video", alone, tagged([*frame, key_image(2)]), words)
    assert "stay as in these pictures until the last image" in text
    assert "plain background" not in text


@pytest.mark.parametrize("backend_id", ["meta.muse-video-2", "fal.muse-video-2"])
def test_both_muse_back_ends_build_the_spec(backend_id: str) -> None:
    model = REGISTRY.get(backend_id)
    spec = emit(scene(), cast_refs(), model, planner_version="rules-1", words=WORDS)
    assert spec.params == {"duration": 11, "ratio": "9:16"}
    assert (spec.dialect, spec.planner_version) == ("muse_video", "rules-1")
    # Every tag of the prompt has its media, and every media a tag that says what it is.
    for media, tag in (("image", "Image"), ("audio", "Audio")):
        count = sum(r.item.media == media for r in spec.references)
        assert {int(n) for n in re.findall(rf"@{tag}(\d+)", spec.prompt)} == set(
            range(1, count + 1)
        )
    adapter = MetaMuseVideoBackend if backend_id.startswith("meta") else FalMuseVideoBackend
    backend = adapter(model, api_key=SecretStr("k"))
    request = backend.build(spec, resolve(spec))
    body = str(request.body)
    for ref in spec.references:
        assert f"https://cdn.test/{ref.item.asset_id}" in body
    assert "carry the movement on" in body


def test_a_model_without_a_dialect_cannot_film() -> None:
    model = REGISTRY.get("fal.muse-video-2").model_copy(update={"prompt_dialect": None})
    with pytest.raises(ConfigError, match="no prompt dialect"):
        emit(unit(), refs(), model, planner_version="rules-1")


def test_timeline_and_unknown_dialect() -> None:
    assert [(t.start_s, t.end_s) for t in timeline(unit())] == [(0.0, 2.0), (2.0, 6.0)]
    with pytest.raises(ConfigError, match="unknown prompt dialect"):
        render_prompt("nope", unit(), tagged(refs()))
