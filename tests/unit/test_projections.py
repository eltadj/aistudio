"""M1-03: reducers are pure; snapshot + tail == full replay; replay is deterministic."""

from __future__ import annotations

import random
import uuid
from datetime import UTC, datetime

from hypothesis import given, settings
from hypothesis import strategies as st

from studio_core.ir import end_of_episode, story_pos
from studio_core.ledger.events import (
    AnomalyRecorded,
    CapsuleVersionPublished,
    ConditionChanged,
    EmotionSet,
    EntityCreated,
    FactDeclared,
    KnowledgeGained,
    Moved,
    OutfitChanged,
    PropTransferred,
    PropTransformed,
    RelationshipChanged,
    Retcon,
    StoredEvent,
    SurfaceAttributeSet,
    ThreadOpened,
    ThreadPaidOff,
)
from studio_core.ledger.projections import (
    EntityState,
    WorldState,
    canonical_order,
    fold_entity,
    fold_world,
    superseded_ids,
)

U = uuid.UUID("10000000-0000-4000-8000-000000000000")
MIRA, GUS, SOCK, LAUNDROMAT = (
    uuid.UUID(f"20000000-0000-4000-8000-00000000000{i}") for i in range(4)
)
WHEN = datetime(2026, 12, 18, tzinfo=UTC)


def stored(seq: int, pos: int, subject: uuid.UUID | None, event: object) -> StoredEvent:
    return StoredEvent(
        id=uuid.UUID(int=seq),
        seq=seq,
        universe_id=U,
        branch="main",
        type=event.type,  # type: ignore[attr-defined]
        subject_id=subject,
        story_pos=pos,
        event=event,  # type: ignore[arg-type]
        source={"kind": "human", "ref": "test"},
        decided_at=WHEN,
    )


def genesis() -> list[StoredEvent]:
    return [
        stored(
            1,
            0,
            MIRA,
            EntityCreated(kind="character", slug="mira", name="Mira", core={"eyes": "green"}),
        ),
        stored(2, 0, GUS, EntityCreated(kind="character", slug="gus", name="Gus")),
        stored(3, 0, SOCK, EntityCreated(kind="prop", slug="red-sock", name="Red sock")),
        stored(
            4, 0, LAUNDROMAT, EntityCreated(kind="location", slug="laundromat", name="Laundromat")
        ),
    ]


characters = st.sampled_from([MIRA, GUS])
anyone = st.sampled_from([MIRA, GUS, LAUNDROMAT, None])
words = st.sampled_from(["a", "b", "c"])
unit = st.floats(min_value=0, max_value=1, allow_nan=False)
signed = st.floats(min_value=-1, max_value=1, allow_nan=False)

event_specs = st.one_of(
    st.tuples(characters, st.builds(OutfitChanged, outfit_slug=words)),
    st.tuples(
        characters,
        st.builds(
            ConditionChanged,
            condition=st.sampled_from(["bandage", "mud"]),
            body_part=st.sampled_from(["hand", ""]),
            side=st.sampled_from(["left", "right"]),
            visible=st.booleans(),
            active=st.booleans(),
        ),
    ),
    st.tuples(characters, st.builds(SurfaceAttributeSet, attr=words, value=words)),
    st.tuples(
        st.sampled_from([MIRA, GUS, SOCK]), st.just(Moved(location_id=LAUNDROMAT, mark="counter"))
    ),
    st.tuples(st.just(SOCK), st.builds(PropTransferred, prop_id=st.just(SOCK), to_ref=anyone)),
    st.tuples(
        st.just(SOCK),
        st.builds(PropTransformed, prop_id=st.just(SOCK), into_slug=words, description=words),
    ),
    st.tuples(
        characters,
        st.builds(EmotionSet, character_id=characters, label=words, valence=signed, arousal=unit),
    ),
    st.tuples(
        st.none(), st.builds(FactDeclared, fact_id=words, statement=words, truth=st.booleans())
    ),
    st.tuples(st.none(), st.builds(ThreadOpened, thread_id=words, setup=words)),
    st.tuples(st.none(), st.builds(ThreadPaidOff, thread_id=words, payoff=words)),
    st.tuples(st.none(), st.builds(AnomalyRecorded, rule_id=words, description=words)),
    st.tuples(
        st.none(),
        st.builds(RelationshipChanged, a=characters, b=characters, kind=words, value=signed),
    ),
    st.tuples(
        st.none(),
        st.builds(KnowledgeGained, character_id=characters, fact_id=words, belief=st.booleans()),
    ),
    st.tuples(
        st.just(MIRA),
        st.builds(
            CapsuleVersionPublished,
            entity_id=st.just(MIRA),
            version=st.integers(min_value=1, max_value=3),
            manifest_sha256=st.sampled_from(["a" * 64, "b" * 64]),
        ),
    ),
    st.tuples(st.none(), st.just("retcon")),
)


@st.composite
def histories(draw: st.DrawFn) -> list[StoredEvent]:
    events = genesis()
    specs = draw(
        st.lists(st.tuples(event_specs, st.integers(min_value=1, max_value=6)), max_size=40)
    )
    for (subject, event), episode in specs:
        seq = len(events) + 1
        if event == "retcon":
            target = draw(st.sampled_from(events))
            event, subject = Retcon(supersedes=target.id, reason="fix"), target.subject_id
        elif hasattr(event, "character_id"):
            subject = event.character_id
        elif isinstance(event, RelationshipChanged):
            subject = event.a
        pos = story_pos(episode, draw(st.integers(min_value=0, max_value=3)))
        events.append(stored(seq, pos, subject, event))
    return canonical_order(events)


@settings(max_examples=150, deadline=None)
@given(histories(), st.integers(min_value=0, max_value=50))
def test_snapshot_plus_tail_equals_full_replay(events: list[StoredEvent], cut: int) -> None:
    sup = superseded_ids(events)
    cut = min(cut, len(events))
    full = fold_world(events, None, sup)
    snapshot = fold_world(events[:cut], None, sup)
    restored = WorldState.model_validate_json(snapshot.model_dump_json())  # stored as JSON
    assert restored == snapshot
    assert fold_world(events[cut:], restored, sup) == full

    for entity in (MIRA, GUS, SOCK):
        mine = [e for e in events if e.subject_id == entity]
        k = min(cut, len(mine))
        snap = EntityState.model_validate_json(
            fold_entity(entity, mine[:k], None, sup).model_dump_json()
        )
        assert fold_entity(entity, mine[k:], snap, sup) == fold_entity(entity, mine, None, sup)
        assert fold_entity(entity, mine, None, sup) == full.entity(entity)


@settings(max_examples=100, deadline=None)
@given(histories(), st.randoms(use_true_random=False))
def test_replay_is_deterministic(events: list[StoredEvent], rnd: random.Random) -> None:
    sup = superseded_ids(events)
    shuffled = list(events)
    rnd.shuffle(shuffled)
    assert fold_world(canonical_order(shuffled), None, sup) == fold_world(events, None, sup)
    assert fold_world(events, None, sup) == fold_world(events, None, sup)


def test_bandage_from_episode_12() -> None:
    events = genesis() + [
        stored(5, story_pos(1, 1), MIRA, OutfitChanged(outfit_slug="uniform")),
        stored(
            6,
            story_pos(12, 2),
            MIRA,
            ConditionChanged(condition="bandage", body_part="hand", side="left"),
        ),
        stored(7, story_pos(3, 1), SOCK, PropTransferred(prop_id=SOCK, to_ref=MIRA)),
        stored(8, story_pos(3, 2), MIRA, Moved(location_id=LAUNDROMAT, mark="counter")),
        stored(
            9,
            story_pos(3, 1),
            None,
            ThreadOpened(thread_id="lost-sock", setup="The red sock vanishes."),
        ),
        stored(10, story_pos(3, 1), None, FactDeclared(fact_id="sock-in-dryer-3", statement="x")),
        stored(
            11, story_pos(3, 3), GUS, KnowledgeGained(character_id=GUS, fact_id="sock-in-dryer-3")
        ),
    ]
    events = canonical_order(events)
    before = fold_entity(MIRA, [e for e in events if e.story_pos <= end_of_episode(11)])
    after = fold_entity(MIRA, [e for e in events if e.story_pos <= end_of_episode(12)])
    assert before.visible_conditions == []
    assert [(c.condition, c.body_part, c.side) for c in after.visible_conditions] == [
        ("bandage", "hand", "left")
    ]
    assert after.outfit == "uniform" and after.core == {"eyes": "green"}
    assert after.provenance["condition.bandage.hand.left"].seq == 6
    assert after.provenance["core.eyes"].seq == 1

    world = fold_world(events)
    assert world.prop_locations() == {SOCK: MIRA}
    assert [p.slug for p in world.props_at(LAUNDROMAT)] == ["red-sock"]  # Mira holds it there
    assert world.who_knows("sock-in-dryer-3") == {GUS: True}
    assert [t.thread_id for t in world.open_threads()] == ["lost-sock"]
    assert world.open_threads()[0].opened_episode == 3
    assert world.by_slug("gus") is not None


def test_the_capsule_version_in_force_follows_story_time() -> None:
    """L1-02: a version applies from its story time on; earlier times keep the previous one."""
    v1 = CapsuleVersionPublished(entity_id=MIRA, version=1, manifest_sha256="a" * 64)
    v2 = CapsuleVersionPublished(entity_id=MIRA, version=2, manifest_sha256="b" * 64)
    events = canonical_order(
        genesis() + [stored(5, story_pos(0), MIRA, v1), stored(6, story_pos(15, 1), MIRA, v2)]
    )
    at = {
        ep: fold_entity(MIRA, [e for e in events if e.story_pos <= end_of_episode(ep)])
        for ep in (14, 15)
    }
    assert (at[14].capsule_version, at[14].capsule_manifest_sha256) == (1, "a" * 64)
    assert (at[15].capsule_version, at[15].capsule_manifest_sha256) == (2, "b" * 64)
    assert at[15].provenance["capsule_version"].seq == 6
    assert fold_entity(GUS, events).capsule_version is None


def test_retcon_hides_the_superseded_event() -> None:
    wrong = stored(5, story_pos(2), MIRA, OutfitChanged(outfit_slug="clown"))
    retcon = stored(6, story_pos(9), MIRA, Retcon(supersedes=wrong.id, reason="never happened"))
    events = canonical_order(genesis() + [wrong, retcon])
    state = fold_entity(MIRA, events, None, superseded_ids(events))
    assert state.outfit is None
