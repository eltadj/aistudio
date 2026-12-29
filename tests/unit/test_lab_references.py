"""L1-04: the Lab's reference planner and the rendering of a PromptDoc into tags."""

from __future__ import annotations

import random
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from studio_core.config import load_lab_presets
from studio_core.errors import InvalidInput
from studio_core.ir.base import EntityRef
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import ReferenceOverride, SpecReference
from studio_core.ir.prompt import MentionSegment, PromptDoc, RefSegment, TextSegment
from studio_core.lab.references import (
    Candidate,
    LabReferencePlan,
    Limits,
    MentionedEntity,
    guidance,
    plan_lab_references,
    render_prompt,
    tags_by_asset,
    usual_outfit,
)

PRESETS = load_lab_presets(Path(__file__).resolve().parents[2] / "config")
CONFIG = PRESETS.references
T0 = datetime(2026, 12, 1, tzinfo=UTC)
IMAGE_LIMITS = Limits(images=10, videos=0, audios=0)


def uid(n: int) -> uuid.UUID:
    return uuid.UUID(int=n)


def item(
    n: int,
    *,
    role: str = "view",
    yaw: int | None = None,
    outfit: str | None = None,
    anchor: bool = False,
    media: str = "image",
    age: int = 0,
    lighting: str | None = None,
    preset: str | None = None,
    from_clip: bool = False,
) -> Candidate:
    return Candidate(
        asset_id=uid(n),
        sha256=f"{n:064x}",
        media=media,  # type: ignore[arg-type]
        capsule_role=role,
        view_yaw=yaw,
        view_pitch=0 if yaw is not None else None,
        outfit=outfit,
        is_anchor=anchor,
        approved_at=T0 + timedelta(hours=age),
        created_at=T0 + timedelta(hours=age),
        lighting=lighting,
        preset=preset,
        from_clip=from_clip,
    )


def entity(
    n: int,
    name: str,
    *items: Candidate,
    kind: str = "character",
    lifecycle: str = "canonical",
) -> MentionedEntity:
    return MentionedEntity(
        ref=EntityRef(entity_id=uid(1000 + n), slug=name.lower()),
        kind=kind,
        name=name,
        lifecycle=lifecycle,
        items=tuple(items),
    )


def plan(
    entities: list[MentionedEntity],
    camera: str = "front",
    limits: Limits = IMAGE_LIMITS,
    **kwargs: object,
):  # type: ignore[no-untyped-def]
    return plan_lab_references(
        entities,
        camera_id=camera,
        camera=PRESETS.camera[camera],
        limits=limits,
        config=CONFIG,
        **kwargs,  # type: ignore[arg-type]
    )


MIRA = entity(
    1,
    "Mira",
    item(1, role="anchor", yaw=0, anchor=True),
    item(2, role="anchor", yaw=45, anchor=True, age=1),
    item(3, yaw=-40, age=2),
    item(4, yaw=90, age=3),
    item(5, role="expression", age=4),
    item(6, role="detail", age=5),
    item(7, role="negative", yaw=0, age=6),
    item(8, role="voice", media="audio", age=7),
)


# ------------------------------------------------------------------ hard constraints
def test_a_character_gets_its_front_anchor_then_the_view_closest_to_the_camera() -> None:
    result = plan([MIRA], camera="three_quarter_left")
    first, second = result.references[:2]
    assert first.item.asset_id == uid(1)
    assert (first.item.reason, first.item.label) == (
        "référence officielle de face",
        "Mira, front anchor",
    )
    assert second.item.asset_id == uid(3)  # yaw -40 is the closest to -45
    assert second.item.reason == "vue la plus proche du trois-quarts gauche"
    assert second.item.label == "Mira, three-quarter left view"
    assert all(r.item.role is RefRole.IDENTITY for r in result.references[:2])
    assert all(r.item.entity == MIRA.ref for r in result.references)
    assert result.problems == []

    right = plan([MIRA], camera="three_quarter_right")
    assert [r.item.asset_id for r in right.references[:2]] == [uid(1), uid(2)]


def test_the_complement_keeps_a_margin_and_never_uses_negatives_or_voices() -> None:
    result = plan([MIRA], limits=Limits(images=5, videos=0, audios=0))
    assert result.count("image") == 5 - CONFIG.margin
    used = {r.item.asset_id for r in result.references}
    assert uid(7) not in used and uid(8) not in used
    roomy = plan([MIRA])
    assert {r.item.asset_id for r in roomy.references} == {uid(n) for n in range(1, 7)}
    detail = next(r for r in roomy.references if r.item.asset_id == uid(6))
    assert (detail.item.role, detail.item.reason) == (RefRole.DETAIL, "détail approuvé")


def test_a_video_takes_somebody_drawn_in_a_set_before_their_plain_portraits() -> None:
    """ST-41: beside portraits on a plain background, a model pastes the person on the set."""
    lived = replace(
        MIRA,
        items=(
            *MIRA.items,
            item(11, yaw=45, age=8, preset="in_set.outdoors"),
            item(12, age=9, preset="in_set.free"),  # a set somebody named: no known angle
            item(13, age=10, from_clip=True),  # a frame of an episode
        ),
    )
    video = plan([lived], camera="three_quarter_right", sets_first=True)
    sent = [r.item.asset_id for r in video.references]
    # The official image, the view in a set close to the camera, the others in a set, a detail.
    assert sent[:2] == [uid(1), uid(11)]
    assert set(sent) == {uid(n) for n in (1, 11, 12, 13, 6)}
    second, third = video.references[1:3]
    assert second.item.label == "Mira, three-quarter right view, in a set"
    assert {second.item.reason, third.item.reason} == {"dessiné dans un décor"}

    # From behind, no picture in a set shows it: the plain view is still the closest.
    back = replace(lived, items=(*lived.items, item(14, yaw=180)))
    behind = plan([back], camera="back", sets_first=True)
    assert behind.references[1].item.asset_id == uid(14)

    # An image asks for the shape: nothing changes for it, nor for whoever has no such picture.
    roomy = Limits(images=20, videos=0, audios=0)
    image = plan([lived], camera="three_quarter_right", limits=roomy)
    assert {r.item.asset_id for r in image.references} >= {uid(n) for n in range(1, 7)}
    assert plan([MIRA], sets_first=True).references == plan([MIRA]).references


def test_a_picture_in_a_set_never_brings_other_clothes() -> None:
    dressed = entity(
        1,
        "Mira",
        item(1, role="anchor", yaw=0, anchor=True),
        item(2, yaw=0, outfit="pyjama"),
        item(3, yaw=45, preset="in_set.outdoors"),
        item(4, role="detail"),
    )
    result = plan([dressed], sets_first=True, outfits={uid(1001): "pyjama"})
    assert {r.item.asset_id for r in result.references} == {uid(1), uid(2), uid(4)}


def test_every_reference_carries_its_source_and_scope() -> None:
    draft = entity(2, "Zoé", item(20, role="anchor", yaw=0, anchor=True), lifecycle="draft")
    sketch = SpecReference(
        item=ReferenceItem(
            asset_id=uid(99),
            sha256="9" * 64,
            media="image",
            role=RefRole.KEYFRAME,
            label="image 1",
            reason="importée par la personne",
        ),
        source="pinned",
        scope="temporary",
    )
    result = plan([MIRA, draft], temporary=[sketch])
    by_asset = {r.item.asset_id: r for r in result.references}
    assert (by_asset[uid(1)].source, by_asset[uid(1)].scope) == ("auto", "canonical")
    assert (by_asset[uid(20)].source, by_asset[uid(20)].scope) == ("auto", "approved")
    assert (by_asset[uid(99)].source, by_asset[uid(99)].scope) == ("pinned", "temporary")
    for ref in result.references:
        assert ref.source in ("auto", "manual", "pinned")
        assert ref.scope in ("canonical", "approved", "candidate", "temporary")
        assert ref.item.reason


def test_props_outfits_and_locations_get_their_anchor_or_plate() -> None:
    cup = entity(3, "Tasse", item(30, anchor=True, role="anchor"), item(31), kind="prop")
    laundry = entity(
        4,
        "Laverie",
        item(40, role="anchor", anchor=True),
        item(41, role="plate", age=1),
        kind="location",
    )
    result = plan([cup, laundry], limits=Limits(images=4, videos=0, audios=0))
    first, second = result.references[:2]
    assert (first.item.asset_id, first.item.role, first.item.reason) == (
        uid(30),
        RefRole.PROP,
        "référence officielle",
    )
    assert (second.item.asset_id, second.item.role, second.item.reason) == (
        uid(41),
        RefRole.LOCATION_PLATE,
        "plaque du lieu",
    )


def test_the_lights_of_a_place_follow_its_official_image() -> None:
    """L2-01: nothing in the Lab says when the scene happens, so no time of day leads."""
    laundry = entity(
        4,
        "Laverie",
        item(40, role="plate", lighting="day"),
        item(41, role="plate", lighting="night", age=1),
        item(42, role="anchor", anchor=True, age=2),
        kind="location",
    )
    sent = plan([laundry]).references
    assert (sent[0].item.asset_id, sent[0].item.reason) == (uid(42), "référence officielle")
    assert {(r.item.label, r.item.role) for r in sent[1:]} == {
        ("Laverie, plate, day light", RefRole.LOCATION_PLATE),
        ("Laverie, plate, night light", RefRole.LOCATION_PLATE),
    }


def test_missing_references_are_reported() -> None:
    bare = entity(5, "Gus", lifecycle="draft")
    unanchored = entity(6, "Nina", item(60, yaw=30))
    archived = entity(7, "Old", item(70, anchor=True, role="anchor"), lifecycle="archived")
    result = plan([bare, unanchored, archived])
    codes = [(p.code, p.entity_id) for p in result.problems]
    assert codes == [
        ("no_references", bare.ref.entity_id),
        ("no_anchor", unanchored.ref.entity_id),
        ("archived", archived.ref.entity_id),
    ]
    assert not result.blocking
    assert [r.item.asset_id for r in result.references] == [uid(60)]


# ------------------------------------------------------------------ outfits
def test_the_outfit_selector_is_followed_and_never_mixed() -> None:
    zoe = entity(
        8,
        "Zoé",
        item(80, role="anchor", yaw=0, anchor=True, outfit="raincoat"),
        item(81, role="anchor", yaw=0, anchor=True, outfit="pyjama", age=1),
        item(82, yaw=-45, outfit="pyjama", age=2),
        item(83, yaw=-45, outfit="raincoat", age=3),
        item(84, role="detail", age=4),
        item(85, role="outfit", outfit="pyjama", age=5),
    )
    pyjama = plan([zoe], camera="three_quarter_left", outfits={zoe.ref.entity_id: "pyjama"})
    assert [r.item.asset_id for r in pyjama.references] == [uid(81), uid(82), uid(85), uid(84)]
    outfit_ref = next(r for r in pyjama.references if r.item.asset_id == uid(85))
    assert (outfit_ref.item.role, outfit_ref.item.reason) == (RefRole.OUTFIT, "tenue pyjama")

    # No selector: the outfit of the first reference chosen, never a second one.
    free = plan([zoe], camera="three_quarter_left")
    outfits = {
        o.outfit for o in zoe.items if o.asset_id in {r.item.asset_id for r in free.references}
    }
    assert outfits - {None} == {"raincoat"}


def test_a_frame_whose_outfit_nobody_said_never_sets_the_official_images_aside() -> None:
    """A frame of a clip is approved as it comes, without the name of what is worn on it."""
    dressed = [
        item(84, role="anchor", yaw=0, anchor=True, outfit="raincoat"),
        item(86, yaw=-45, outfit="raincoat", age=1),
        item(87, yaw=45, outfit="raincoat", age=2),
    ]
    frame = item(88, age=3)
    zoe = entity(7, "Zoé", *dressed)
    before = plan([zoe])
    after = plan([replace(zoe, items=(*zoe.items, frame))])
    assert [r.item.asset_id for r in after.references] == [
        r.item.asset_id for r in before.references
    ]
    assert len(before.references) == 3 and not after.problems
    # Her official image shows her usual look: the coat made later never slips in.
    usual = [item(84, role="anchor", yaw=0, anchor=True), *dressed[1:]]
    assert usual_outfit(usual) is None


def test_an_override_adding_a_second_outfit_is_reported() -> None:
    zoe = entity(
        9,
        "Zoé",
        item(90, role="anchor", yaw=0, anchor=True, outfit="raincoat"),
        item(91, yaw=0, outfit="pyjama"),
    )
    pyjama = ReferenceItem(
        asset_id=uid(91),
        sha256=f"{91:064x}",
        media="image",
        role=RefRole.IDENTITY,
        entity=zoe.ref,
        label="Zoé, pyjama",
        reason="ajoutée à la main",
    )
    result = plan([zoe], overrides=[ReferenceOverride(op="add", item=pyjama)])
    assert [p.code for p in result.problems] == ["two_outfits"]
    assert not result.blocking  # a soft constraint: the person decides


# ------------------------------------------------------------------ limits
def test_temporary_references_push_out_automatic_ones_first() -> None:
    temporary = [
        SpecReference(
            item=ReferenceItem(
                asset_id=uid(500 + i),
                sha256=f"{500 + i:064x}",
                media="image",
                role=RefRole.KEYFRAME,
                label=f"image {i}",
                reason="déposée dans le prompt",
            ),
            source="manual",
            scope="temporary",
        )
        for i in range(3)
    ]
    result = plan([MIRA], limits=Limits(images=4, videos=0, audios=0), temporary=temporary)
    assert result.count("image") == 4
    assert [r.item.asset_id for r in result.references] == [uid(1), uid(500), uid(501), uid(502)]
    assert [p.code for p in result.problems] == ["dropped"]


def crowd(n: int, name: str, views: int, kind: str = "character") -> MentionedEntity:
    """An entity with an official image and `views` other ones, all approved."""
    first = item(n * 100, role="anchor", yaw=0 if kind == "character" else None, anchor=True)
    others = [item(n * 100 + i, yaw=(i * 37) % 180, age=i) for i in range(1, views + 1)]
    return entity(n, name, first, *others, kind=kind)


def shares(result: LabReferencePlan) -> dict[str, int]:
    found: dict[str, int] = {}
    for r in result.references:
        who = r.item.entity.slug if r.item.entity else r.item.role.value
        found[who] = found.get(who, 0) + 1
    return found


def test_several_entities_share_the_places_up_to_a_quota_by_kind() -> None:
    """L2-06: nobody fills the request alone, whatever the number of approved images."""
    mira, theo = crowd(2, "Mira", 30), crowd(3, "Theo", 5)
    place = crowd(4, "Laverie", 6, kind="location")
    big = Limits(images=20, videos=0, audios=0)
    result = plan([mira, theo, place], limits=big)
    assert shares(result) == {
        "mira": CONFIG.quota["character"],
        "theo": CONFIG.quota["character"],
        "laverie": CONFIG.quota["location"],
    }
    # Fewer places: dealt in turn, within one image of each other, the margin left free.
    tight = shares(plan([mira, theo, place], limits=Limits(images=8, videos=0, audios=0)))
    assert sum(tight.values()) == 8 - CONFIG.margin
    assert max(tight.values()) - min(tight.values()) <= 1
    # Alone in the prompt, an entity has no quota.
    assert shares(plan([mira], limits=big)) == {"mira": 20 - CONFIG.margin}


def test_each_entity_keeps_its_official_image_when_the_model_takes_few() -> None:
    people = [crowd(n, name, 4) for n, name in ((2, "Mira"), (3, "Theo"), (5, "Zoe"))]
    result = plan(people, limits=Limits(images=3, videos=0, audios=0))
    assert [r.item.asset_id for r in result.references] == [uid(200), uid(300), uid(500)]
    assert {p.code for p in result.problems} == {"dropped"}
    # Fewer images than people: the last one is named, not lost in silence.
    result = plan(people, limits=Limits(images=2, videos=0, audios=0))
    assert shares(result) == {"mira": 1, "theo": 1}
    left = next(p for p in result.problems if p.code == "left_out")
    assert left.entity_id == uid(1005) and "Zoe" in left.message


def test_the_style_of_the_universe_follows_and_leaves_first() -> None:
    style = [
        SpecReference(
            item=ReferenceItem(
                asset_id=uid(900),
                sha256=f"{900:064x}",
                media="image",
                role=RefRole.STYLE,
                label="style de l’univers",
                reason="style de l’univers",
            ),
            source="auto",
            scope="approved",
        )
    ]
    mira, theo = crowd(2, "Mira", 4), crowd(3, "Theo", 4)
    result = plan([mira, theo], style=style)
    assert shares(result)["style"] == 1
    text = guidance(result.references, [mira, theo], [uid(900)], CONFIG)
    tag = tags_by_asset(result.references)[uid(900)]
    assert f"art style of {tag}" in text and "Mira and Theo are different people" in text
    # Removed like any other reference: nothing is said of it any more.
    removed = plan(
        [mira],
        style=style,
        overrides=[ReferenceOverride(op="remove", target_asset_id=uid(900))],
    )
    assert "style" not in shares(removed)
    assert guidance(removed.references, [mira], [uid(900)], CONFIG) == ""
    # No room: the style leaves before anyone's only image.
    tight = plan([mira, theo], style=style, limits=Limits(images=2, videos=0, audios=0))
    assert shares(tight) == {"mira": 1, "theo": 1}


def test_overrides_apply_by_kind_and_may_break_the_margin_not_the_maximum() -> None:
    def ref(n: int) -> ReferenceItem:
        return ReferenceItem(
            asset_id=uid(n),
            sha256=f"{n:064x}",
            media="image",
            role=RefRole.STYLE,
            label=f"style {n}",
            reason="choisie à la main",
        )

    limits = Limits(images=4, videos=0, audios=0)
    base = plan([MIRA], limits=limits)
    assert [r.item.asset_id for r in base.references] == [uid(1), uid(3)]  # -40° beats 45°
    overrides = [
        ReferenceOverride(op="pin", item=ref(700)),
        ReferenceOverride(op="add", item=ref(701)),
        ReferenceOverride(op="replace", target_asset_id=uid(3), item=ref(702)),
        ReferenceOverride(op="remove", target_asset_id=uid(1)),
    ]
    result = plan([MIRA], limits=limits, overrides=overrides, scopes={uid(701): "approved"})
    assert [(r.item.asset_id, r.source, r.scope) for r in result.references] == [
        (uid(702), "manual", "temporary"),
        (uid(701), "manual", "approved"),
        (uid(700), "pinned", "temporary"),
    ]
    assert result.problems == []  # 3 images: past the margin, within the maximum

    crowded = plan(
        [MIRA],
        limits=limits,
        overrides=[ReferenceOverride(op="add", item=ref(800 + i)) for i in range(3)],
    )
    assert crowded.count("image") == 5 and crowded.blocking
    assert [p.code for p in crowded.problems] == ["over_limit"]

    with pytest.raises(InvalidInput):
        plan([MIRA], overrides=[ReferenceOverride(op="remove", target_asset_id=uid(12345))])


# ------------------------------------------------------------------ properties
@st.composite
def worlds(draw: st.DrawFn) -> tuple[list[MentionedEntity], Limits, str, dict[uuid.UUID, str]]:
    counter = iter(range(1, 10_000))
    entities = []
    for e in range(draw(st.integers(1, 4))):
        items = [
            item(
                next(counter),
                role=draw(st.sampled_from(["anchor", "view", "expression", "outfit", "detail"])),
                yaw=draw(st.one_of(st.none(), st.integers(-180, 180))),
                outfit=draw(st.sampled_from([None, None, "raincoat", "pyjama", "coat"])),
                anchor=draw(st.booleans()),
                age=draw(st.integers(0, 50)),
            )
            for _ in range(draw(st.integers(0, 12)))
        ]
        entities.append(
            entity(
                e,
                f"E{e}",
                *items,
                kind=draw(st.sampled_from(["character", "prop", "location", "creature"])),
                lifecycle=draw(st.sampled_from(["canonical", "draft", "approved"])),
            )
        )
    limits = Limits(images=draw(st.integers(1, 10)), videos=0, audios=0)
    camera = draw(st.sampled_from(sorted(PRESETS.camera)))
    outfits = {
        e.ref.entity_id: o
        for e in entities
        if (o := draw(st.sampled_from([None, "raincoat", "pyjama"]))) is not None
    }
    return entities, limits, camera, outfits


@settings(max_examples=200, deadline=None)
@given(worlds())
def test_the_planner_is_deterministic_bounded_and_never_mixes_outfits(
    world: tuple[list[MentionedEntity], Limits, str, dict[uuid.UUID, str]],
) -> None:
    entities, limits, camera, outfits = world
    result = plan(entities, camera=camera, limits=limits, outfits=outfits)

    # Deterministic, whatever order the capsule items come in.
    shuffled = [
        MentionedEntity(
            ref=e.ref,
            kind=e.kind,
            name=e.name,
            lifecycle=e.lifecycle,
            items=tuple(random.Random(7).sample(e.items, len(e.items))),
        )
        for e in entities
    ]
    again = plan(shuffled, camera=camera, limits=limits, outfits=outfits)
    assert again.references == result.references

    assert result.count("image") <= limits.images  # at most the model's maximum
    assert not result.blocking
    items = {i.asset_id: i for e in entities for i in e.items}
    for e in entities:
        worn = {
            items[r.item.asset_id].outfit
            for r in result.references
            if r.item.entity == e.ref and items[r.item.asset_id].outfit is not None
        }
        assert len(worn) <= 1  # never two outfits for one entity
        if e.ref.entity_id in outfits and worn:
            assert worn == {outfits[e.ref.entity_id]}
    assert len({r.item.asset_id for r in result.references}) == len(result.references)


# ------------------------------------------------------------------ rendering
def test_a_prompt_renders_mentions_with_their_tags_and_current_names() -> None:
    result = plan([MIRA], limits=Limits(images=4, videos=0, audios=0))
    sketch = uid(42)
    refs = [
        *result.references,
        SpecReference(
            item=ReferenceItem(
                asset_id=sketch,
                sha256="4" * 64,
                media="image",
                role=RefRole.KEYFRAME,
                label="image 1",
                reason="déposée dans le prompt",
            ),
            source="manual",
            scope="temporary",
        ),
    ]
    gus = EntityRef(entity_id=uid(77), slug="gus")
    doc = PromptDoc(
        segments=[
            MentionSegment(entity=MIRA.ref, label="Mira"),
            TextSegment(text=" holds a cup like "),
            RefSegment(asset_id=sketch),
            TextSegment(text=", next to "),
            MentionSegment(entity=gus, label="Gus"),
            TextSegment(text="  at night. "),
            RefSegment(asset_id=uid(43)),
        ]
    )
    assert tags_by_asset(refs) == {uid(1): "@Image1", uid(3): "@Image2", sketch: "@Image3"}
    stored = doc.model_dump()
    text = render_prompt(doc, refs, {MIRA.ref.entity_id: "Mira Okafor"})
    assert text == "Mira Okafor (@Image1 @Image2) holds a cup like @Image3, next to Gus at night."
    # A rename shows at the next rendering; the stored mention is untouched.
    assert render_prompt(doc, refs, {MIRA.ref.entity_id: "Mira"}).startswith("Mira (@Image1")
    assert doc.model_dump() == stored
    assert doc.segments[0] == MentionSegment(entity=MIRA.ref, label="Mira")


def test_tags_are_numbered_per_media() -> None:
    def ref(n: int, media: str) -> SpecReference:
        return SpecReference(
            item=ReferenceItem(
                asset_id=uid(n),
                sha256=f"{n:064x}",
                media=media,  # type: ignore[arg-type]
                role=RefRole.MOTION if media == "video" else RefRole.KEYFRAME,
                label=f"{media} {n}",
                reason="test",
            ),
            source="manual",
            scope="temporary",
        )

    refs = [ref(1, "image"), ref(2, "video"), ref(3, "image"), ref(4, "audio"), ref(5, "video")]
    assert list(tags_by_asset(refs).values()) == [
        "@Image1",
        "@Video1",
        "@Image2",
        "@Audio1",
        "@Video2",
    ]


def test_a_reference_the_model_never_takes_is_said_before_the_estimate() -> None:
    """L2-08: fal makes a new video from images and sounds only."""
    clip = ReferenceItem(
        asset_id=uid(900),
        sha256=f"{900:064x}",
        media="video",
        role=RefRole.MOTION,
        label="marche",
        reason="choisie à la main",
    )
    override = [ReferenceOverride(op="add", item=clip)]
    refused = plan([MIRA], limits=Limits(images=4, videos=0, audios=0), overrides=override)
    assert [(p.code, p.blocking) for p in refused.problems] == [("not_taken", True)]
    assert "modifiez la vidéo elle-même" in refused.problems[0].message
    taken = plan([MIRA], limits=Limits(images=4, videos=1, audios=0), overrides=override)
    assert taken.problems == [] and taken.count("video") == 1
