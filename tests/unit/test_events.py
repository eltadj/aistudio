"""M1-02: event catalogue and proposed-event validation."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from studio_core.ids import uuid7
from studio_core.ir import StoryTime, story_pos
from studio_core.ledger.events import (
    EVENT_TYPES,
    ConditionChanged,
    CoreAttributeSet,
    EntityCreated,
    EventOp,
    PropTransferred,
    conflict_keys,
    parse_event,
    payload_json,
    touches_core,
)

MIRA = uuid.uuid4()
SOCK = uuid.uuid4()


def test_every_event_type_parses_and_round_trips() -> None:
    samples = {
        "EntityCreated": {"kind": "character", "slug": "mira", "name": "Mira"},
        "CoreAttributeSet": {"attr": "eye_color", "value": "green"},
        "SurfaceAttributeSet": {"attr": "hair", "value": "messy"},
        "OutfitChanged": {"outfit_slug": "rain-coat"},
        "ConditionChanged": {"condition": "bandage", "body_part": "hand", "side": "left"},
        "Moved": {"location_id": str(uuid.uuid4()), "mark": "counter"},
        "PropTransferred": {"prop_id": str(SOCK), "to_ref": str(MIRA)},
        "PropTransformed": {"prop_id": str(SOCK), "into_slug": "red-scarf", "description": "x"},
        "FactDeclared": {"fact_id": "dryer-7-exists", "statement": "There is a 7th dryer."},
        "KnowledgeGained": {"character_id": str(MIRA), "fact_id": "dryer-7-exists"},
        "RelationshipChanged": {"a": str(MIRA), "b": str(SOCK), "kind": "trust", "value": 0.4},
        "EmotionSet": {"character_id": str(MIRA), "label": "wary", "valence": -0.2, "arousal": 0.6},
        "ThreadOpened": {"thread_id": "lost-sock", "setup": "A red sock vanishes."},
        "ThreadPaidOff": {"thread_id": "lost-sock", "payoff": "It became a scarf."},
        "AnomalyRecorded": {"rule_id": "laundromat-six-dryers", "description": "Dryer 7"},
        "EpisodePublished": {"episode_id": str(uuid.uuid4()), "branch": "ep-14"},
        "Retcon": {"supersedes": str(uuid.uuid4()), "reason": "continuity fix"},
        "CapsuleVersionPublished": {
            "entity_id": str(MIRA),
            "version": 1,
            "manifest_sha256": "7c1e" + "0" * 60,
        },
    }
    assert set(samples) == set(EVENT_TYPES)
    for type_, payload in samples.items():
        event = parse_event(type_, payload)
        assert event.type == type_
        assert parse_event(type_, payload_json(event)) == event
        assert "type" not in payload_json(event)


def test_unknown_fields_and_bad_values_are_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_event("OutfitChanged", {"outfit_slug": "coat", "colour": "red"})
    with pytest.raises(ValidationError):
        parse_event(
            "RelationshipChanged", {"a": str(MIRA), "b": str(SOCK), "kind": "t", "value": 2}
        )
    with pytest.raises(ValidationError):
        parse_event("EntityCreated", {"kind": "character", "slug": "Not A Slug", "name": "x"})
    with pytest.raises(ValidationError):
        parse_event("Teleported", {})
    for bad in (
        {"version": 0, "manifest_sha256": "a" * 64},
        {"version": 1, "manifest_sha256": "A"},
    ):
        with pytest.raises(ValidationError):
            parse_event("CapsuleVersionPublished", {"entity_id": str(MIRA), **bad})


def test_capsule_version_subject_and_conflicts() -> None:
    """Revision 2: the entity is the subject; two versions of one capsule conflict."""
    published = parse_event(
        "CapsuleVersionPublished",
        {"entity_id": str(MIRA), "version": 2, "manifest_sha256": "b" * 64},
    )
    op = EventOp(story_pos=0, event=published)
    assert op.subject_id == MIRA
    assert conflict_keys(MIRA, published) == {(str(MIRA), "capsule_version")}


def test_event_op_fills_the_natural_subject_and_story_time() -> None:
    op = EventOp(at=StoryTime(episode=3, scene=1), event=PropTransferred(prop_id=SOCK, to_ref=MIRA))
    assert op.subject_id == SOCK
    assert op.pos == story_pos(3, 1)
    with pytest.raises(ValidationError, match="contradicts"):
        EventOp(subject_id=MIRA, story_pos=0, event=PropTransferred(prop_id=SOCK))
    with pytest.raises(ValidationError, match="needs a subject_id"):
        EventOp(story_pos=0, event=ConditionChanged(condition="bandage"))
    with pytest.raises(ValidationError, match="exactly one"):
        EventOp(subject_id=MIRA, event=ConditionChanged(condition="bandage"))


def test_core_detection_and_conflict_keys() -> None:
    assert touches_core(CoreAttributeSet(attr="eyes", value="green"))
    assert touches_core(EntityCreated(kind="character", slug="m", name="M", core={"eyes": "g"}))
    assert not touches_core(EntityCreated(kind="prop", slug="sock", name="Sock"))
    bandage = ConditionChanged(condition="bandage", body_part="hand", side="left")
    assert conflict_keys(MIRA, bandage) == {(str(MIRA), "condition.bandage.hand.left")}
    assert conflict_keys(None, PropTransferred(prop_id=SOCK)) == {(str(SOCK), "holder")}


def test_uuid7_is_time_ordered_and_versioned() -> None:
    ids = [uuid7() for _ in range(2000)]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)
    assert all(u.version == 7 and u.variant == uuid.RFC_4122 for u in ids)
