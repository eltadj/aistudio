"""M1-06: publication merge of an episode branch into main."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest
from sqlalchemy import func, select

from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import BranchConflict, InvalidInput, InvalidStateTransition
from studio_core.ir import end_of_episode, story_pos
from studio_core.ledger.branches import BranchService
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import (
    ConditionChanged,
    EmotionSet,
    EntityCreated,
    EpisodePublished,
    EventOp,
    OutfitChanged,
    Retcon,
)
from studio_core.ledger.projections import Projector
from studio_core.ledger.store import MAIN, EventStore, create_universe

pytestmark = pytest.mark.integration
EP14 = "ep-14"


@dataclass
class World:
    uid: uuid.UUID
    mira: uuid.UUID
    gus: uuid.UUID


async def write(db: Database, w: World, branch: str, *ops: EventOp) -> None:
    async with db.session() as s:
        cs = await ChangeSetService(s).propose(
            w.uid,
            branch,
            list(ops),
            author_kind="human",
            author="creator@example.com",
            summary="test",
        )
        assert cs.status == "applied", ChangeSetService.report_of(cs).to_text()


def outfit(who: uuid.UUID, slug: str, ep: int = 14) -> EventOp:
    return EventOp(
        subject_id=who, story_pos=story_pos(ep, 1), event=OutfitChanged(outfit_slug=slug)
    )


def emotion(who: uuid.UUID, label: str) -> EventOp:
    return EventOp(
        story_pos=story_pos(14),
        event=EmotionSet(character_id=who, label=label, valence=0, arousal=0.5),
    )


@pytest.fixture
async def world(db: Database) -> World:
    mira, gus = uuid.uuid4(), uuid.uuid4()
    async with db.session() as s:
        u = await create_universe(s, slug="moon", name="Moon Laundromat")
    w = World(u.id, mira, gus)
    await write(
        db,
        w,
        MAIN,
        EventOp(
            subject_id=mira,
            story_pos=0,
            event=EntityCreated(kind="character", slug="mira", name="Mira"),
        ),
        EventOp(
            subject_id=gus,
            story_pos=0,
            event=EntityCreated(kind="character", slug="gus", name="Gus"),
        ),
        outfit(mira, "uniform", ep=1),
    )
    async with db.session() as s:
        await EventStore(s).create_branch(u.id, EP14)
    return w


async def count_events(db: Database, w: World, branch: str) -> int:
    async with db.session() as s:
        stmt = (
            select(func.count())
            .select_from(models.Event)
            .where(models.Event.universe_id == w.uid, models.Event.branch == branch)
        )
        return int((await s.execute(stmt)).scalar_one())


async def test_merge_without_conflict_copies_events_and_publishes(
    db: Database, world: World
) -> None:
    w = world
    await write(db, w, EP14, outfit(w.mira, "pyjamas"), emotion(w.gus, "proud"))
    await write(
        db,
        w,
        EP14,
        EventOp(
            subject_id=w.mira,
            story_pos=story_pos(14, 2),
            event=ConditionChanged(condition="bandage", body_part="hand", side="left"),
        ),
    )
    async with db.session() as s:
        await EventStore(s).create_branch(w.uid, "ep-15")  # forked before the merge
    # main moves on, on another attribute of the same subject: not a conflict
    await write(db, w, MAIN, emotion(w.mira, "sleepy"))

    async with db.session() as s:
        result = await BranchService(s).publish(w.uid, EP14, author="creator@example.com")
    assert (
        result.copied == 3 and result.snapshot_pos == end_of_episode(14) and result.snapshots == 2
    )

    async with db.session() as s:
        store = EventStore(s)
        main = await store.read(w.uid, MAIN, order="seq")
        assert (await store.get_branch(w.uid, EP14)).status == "merged"
        copies = [e for e in main if e.source.get("merged_from") == EP14]
        assert [e.type for e in copies] == ["OutfitChanged", "EmotionSet", "ConditionChanged"]
        assert all(e.change_set_id is not None for e in copies)
        published = main[-1]
        assert isinstance(published.event, EpisodePublished) and published.event.branch == EP14
        assert (
            published.story_pos == end_of_episode(14) and published.id == result.published_event_id
        )

        projector = Projector(s)
        mira = await projector.entity_state(w.uid, w.mira)
        assert (
            mira.outfit == "pyjamas" and mira.emotion is not None and mira.emotion.label == "sleepy"
        )
        assert [c.side for c in mira.visible_conditions] == ["left"]
        snaps = (await s.execute(select(models.EntityStateSnapshot))).scalars().all()
        assert {sn.story_pos for sn in snaps} == {end_of_episode(14)}
        # a branch forked before the merge keeps its view
        ep15 = await projector.entity_state(w.uid, w.mira, branch="ep-15")
        assert ep15.outfit == "uniform"


async def test_conflict_on_same_subject_and_attribute_stops_the_merge(
    db: Database, world: World
) -> None:
    w = world
    await write(db, w, EP14, outfit(w.mira, "pyjamas"))
    await write(db, w, MAIN, outfit(w.mira, "raincoat"))
    before = await count_events(db, w, MAIN)

    async with db.session() as s:
        preview = await BranchService(s).preview_merge(w.uid, EP14)
    assert [(c.subject, c.attribute, c.main_type) for c in preview] == [
        (str(w.mira), "outfit", "OutfitChanged")
    ]

    with pytest.raises(BranchConflict) as exc:
        async with db.session() as s:
            await BranchService(s).publish(w.uid, EP14, author="creator@example.com")
    problem = exc.value.to_problem()
    assert problem["status"] == 409 and problem["code"] == "branch_conflict"
    assert problem["conflicts"][0]["attribute"] == "outfit"

    assert await count_events(db, w, MAIN) == before
    async with db.session() as s:
        assert (await EventStore(s).get_branch(w.uid, EP14)).status == "open"


async def test_retcon_of_a_branch_event_follows_the_copy(db: Database, world: World) -> None:
    w = world
    await write(db, w, EP14, outfit(w.gus, "scarf"))
    async with db.session() as s:
        (target,) = await EventStore(s).read(w.uid, EP14, own_only=True)
    await write(
        db,
        w,
        EP14,
        EventOp(
            story_pos=story_pos(14, 3), event=Retcon(supersedes=target.id, reason="no scarf yet")
        ),
    )

    async with db.session() as s:
        await BranchService(s).publish(w.uid, EP14, author="creator@example.com")
    async with db.session() as s:
        main = await EventStore(s).read(w.uid, MAIN, order="seq")
        copy = next(
            e
            for e in main
            if e.type == "OutfitChanged" and e.source.get("branch_event_id") == str(target.id)
        )
        retcon = next(e for e in main if e.type == "Retcon")
        assert isinstance(retcon.event, Retcon) and retcon.event.supersedes == copy.id
        assert copy.superseded_by == retcon.id
        assert (await Projector(s).entity_state(w.uid, w.gus)).outfit is None


async def test_published_and_abandoned_branches_are_closed(db: Database, world: World) -> None:
    w = world
    async with db.session() as s:
        svc = BranchService(s)
        await svc.publish(w.uid, EP14, author="creator@example.com")
        with pytest.raises(InvalidStateTransition):
            await svc.publish(w.uid, EP14, author="creator@example.com")
        with pytest.raises(InvalidInput):
            await svc.publish(w.uid, MAIN, author="creator@example.com")
        await EventStore(s).create_branch(w.uid, "ep-15")
        await svc.abandon(w.uid, "ep-15")
        with pytest.raises(InvalidStateTransition):
            await svc.abandon(w.uid, "ep-15")
    async with db.session() as s:
        cs = await ChangeSetService(s).propose(
            w.uid,
            EP14,
            [outfit(w.mira, "coat")],
            author_kind="agent",
            author="a",
            summary="late",
            auto_apply=False,
        )
        with pytest.raises(InvalidStateTransition):
            await ChangeSetService(s).apply(cs.id)
