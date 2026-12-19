"""M3-09: revision 2 IR (ADR 0004): prompts with mentions, profiles, generation specs,
reference overrides and capsule manifests."""

from __future__ import annotations

import uuid

import pytest
from pydantic import BaseModel, ValidationError

from studio_core.ir import (
    CapsuleManifest,
    EntityProfile,
    Framing,
    GenerationSpec,
    MentionSegment,
    PromptDoc,
    ReferenceAttrs,
    ReferenceOverride,
    RefSegment,
    Region,
    SpecReference,
    TextSegment,
)
from tests.factories import GUS, MIRA, asset_uuid, ref_item, spec

UPLOAD = uuid.UUID("00000000-0000-4000-9000-00000000abcd")


def prompt() -> PromptDoc:
    return PromptDoc(
        segments=[
            MentionSegment(entity=MIRA, label="Mira"),
            TextSegment(text=" and "),
            MentionSegment(entity=GUS, label="Gus"),
            TextSegment(text=" share a coffee, like "),
            RefSegment(asset_id=UPLOAD),
            TextSegment(text=", with "),
            MentionSegment(entity=MIRA, label="Mira"),
            TextSegment(text=" laughing."),
        ]
    )


def roundtrip[T: BaseModel](model: T) -> T:
    again = type(model).model_validate_json(model.model_dump_json())
    assert again == model
    return again


def test_prompt_doc_keeps_mentions_bound_to_entity_ids() -> None:
    doc = roundtrip(prompt())
    assert doc.plain_text() == "@Mira and @Gus share a coffee, like [image], with @Mira laughing."
    assert doc.mentioned() == [MIRA, GUS]  # first occurrence order, no duplicates
    assert doc.ref_asset_ids() == [UPLOAD]
    data = doc.model_dump(mode="json")
    assert data["segments"][0] == {
        "ir_version": "1",
        "kind": "mention",
        "entity": {"ir_version": "1", "entity_id": str(MIRA.entity_id), "slug": "mira"},
        "label": "Mira",
    }
    assert PromptDoc.of_text("a red sock").plain_text() == "a red sock"
    assert PromptDoc.of_text("").segments == []
    with pytest.raises(ValidationError, match="needs some text"):
        PromptDoc(segments=[TextSegment(text="   ")])
    with pytest.raises(ValidationError):
        PromptDoc.model_validate({"segments": [{"kind": "shout", "text": "x"}]})
    with pytest.raises(ValidationError):  # extra="forbid" like every IR model
        MentionSegment.model_validate({"entity": MIRA.model_dump(), "label": "M", "colour": 1})


def test_entity_profile() -> None:
    profile = roundtrip(
        EntityProfile(
            kind="character",
            name="Arthur Penn",
            logline="Night watchman who talks to the machines.",
            core={"silhouette": "hunched, 1.68 m", "face": "round, bushy eyebrows"},
            surface={"outfit": "oversized mustard jumper"},
            palette=["#C9A227", "#3b4a5a"],
            donts=["never glasses"],
            tags=["old", "gentle"],
            generation_prompt=PromptDoc.of_text("An old night watchman, hunched..."),
        )
    )
    assert profile.palette[0] == "#C9A227"
    with pytest.raises(ValidationError, match="#RRGGBB"):
        EntityProfile.model_validate({**profile.model_dump(), "palette": ["mustard"]})
    with pytest.raises(ValidationError):
        EntityProfile.model_validate({**profile.model_dump(), "kind": "spaceship"})


def test_reference_attrs_and_region() -> None:
    attrs = roundtrip(ReferenceAttrs(view_yaw=-45, expression="joy", framing=Framing.MCU))
    assert attrs.lighting is None
    with pytest.raises(ValidationError):
        ReferenceAttrs(view_yaw=200)

    assert roundtrip(Region(box=(0.1, 0.5, 0.3, 0.2))).box == (0.1, 0.5, 0.3, 0.2)
    assert roundtrip(Region(t_start_ms=2000, t_end_ms=3000)).box is None
    for bad, message in [
        ({}, "needs a box"),
        ({"box": (0.8, 0.1, 0.3, 0.2)}, "past the edge"),
        ({"box": (0.1, 0.1, 0.0, 0.2)}, "positive size"),
        ({"box": (-0.1, 0.1, 0.2, 0.2)}, "in \\[0, 1\\]"),
        ({"t_start_ms": 1000}, "both"),
        ({"t_start_ms": 3000, "t_end_ms": 2000}, "after"),
    ]:
        with pytest.raises(ValidationError, match=message):
            Region.model_validate(bad)


def test_reference_override_operands() -> None:
    item = ref_item("image", 3)
    for override in [
        ReferenceOverride(op="add", item=item, note="the pyjama look"),
        ReferenceOverride(op="remove", target_asset_id=asset_uuid("image", 0)),
        ReferenceOverride(op="replace", target_asset_id=asset_uuid("image", 0), item=item),
        ReferenceOverride(op="pin", item=item),
    ]:
        roundtrip(override)
    for bad, message in [
        ({"op": "add"}, "add needs item"),
        ({"op": "remove", "item": item}, "remove needs target_asset_id"),
        ({"op": "remove", "target_asset_id": UPLOAD, "item": item}, "remove takes no item"),
        ({"op": "replace", "item": item}, "replace needs target_asset_id"),
        ({"op": "pin", "item": item, "target_asset_id": UPLOAD}, "pin takes no target"),
    ]:
        with pytest.raises(ValidationError, match=message):
            ReferenceOverride.model_validate(bad)


def test_generation_spec_roundtrip_and_coherence() -> None:
    s = roundtrip(
        spec(
            media="image",
            operator="edit",
            source=True,
            prompt="",
            instruction="pointier ears, nothing else",
            region=Region(box=(0.2, 0.0, 0.6, 0.3)),
        )
    )
    assert s.reference_items()[0].asset_id == asset_uuid("image", 0)
    expected = SpecReference(item=ref_item("image", 0), source="auto", scope="approved")
    assert s.references[0] == expected
    assert "url" not in s.model_dump_json()  # a spec never holds a URL

    for kwargs, message in [
        ({"media": "audio", "operator": "edit"}, "does not apply to audio"),
        ({"operator": "continue"}, "continue needs source_asset_id"),
        ({"operator": "generate", "source": True}, "generate takes no source_asset_id"),
        ({"region": Region(box=(0, 0, 1, 1))}, "only an edit targets a region"),
        ({"prompt": "  "}, "generate needs a prompt"),
        ({"operator": "edit", "source": True, "prompt": ""}, "needs a prompt or an instruction"),
        ({"references": [ref_item("image", 0), ref_item("image", 0)]}, "referenced twice"),
        ({"n_outputs": 0}, "greater than or equal to 1"),
    ]:
        with pytest.raises(ValidationError, match=message):
            spec(**kwargs)  # type: ignore[arg-type]
    tts = GenerationSpec(
        media="audio", operator="tts", backend_id="fake.voice", prompt="That's the sock!"
    )
    assert roundtrip(tts).references == []


def test_capsule_manifest() -> None:
    face, three_q, voice = ref_item("image", 0), ref_item("image", 2), ref_item("audio", 0)
    manifest = roundtrip(
        CapsuleManifest(
            entity=MIRA,
            version=2,
            items=[face, three_q, voice],
            anchors=[face.asset_id],
            voice_asset_id=voice.asset_id,
            voice_settings={"provider": "elevenlabs", "voice_id": "v-123"},
            embedding_model="dinov2-vitl14",
        )
    )
    assert manifest.anchors == [face.asset_id]
    with pytest.raises(ValidationError, match="anchors not in the manifest"):
        CapsuleManifest(entity=MIRA, version=1, items=[face], anchors=[three_q.asset_id])
    with pytest.raises(ValidationError, match="voice asset"):
        CapsuleManifest(
            entity=MIRA, version=1, items=[face], anchors=[], voice_asset_id=voice.asset_id
        )
    with pytest.raises(ValidationError):
        CapsuleManifest(entity=MIRA, version=0, items=[], anchors=[])
