"""M1-03: Projector over the database, with snapshots and their invalidation."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, update

from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ir import end_of_episode, story_pos
from studio_core.ledger.events import (
    ConditionChanged,
    EntityCreated,
    EventOp,
    OutfitChanged,
    Retcon,
)
from studio_core.ledger.projections import Projector
from studio_core.ledger.store import MAIN, EventStore, create_universe

pytestmark = pytest.mark.integration
SRC = {"kind": "human", "ref": "test"}


async def _setup(db: Database) -> tuple[uuid.UUID, uuid.UUID]:
    mira = uuid.uuid4()
    async with db.session() as s:
        u = await create_universe(s, slug=f"u-{uuid.uuid4().hex[:6]}", name="Moon Laundromat")
        await EventStore(s).append(
            u.id,
            MAIN,
            [
                EventOp(
                    subject_id=mira,
                    story_pos=0,
                    event=EntityCreated(kind="character", slug="mira", name="Mira"),
                ),
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(1, 1),
                    event=OutfitChanged(outfit_slug="uniform"),
                ),
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(12, 2),
                    event=ConditionChanged(condition="bandage", body_part="hand", side="left"),
                ),
            ],
            source=SRC,
        )
    return u.id, mira


async def _poison_snapshot(db: Database, mira: uuid.UUID) -> None:
    """Mark the stored snapshot so that a test can tell whether it was used."""
    async with db.session() as s:
        snap = (await s.execute(select(models.EntityStateSnapshot))).scalar_one()
        state = dict(snap.state)
        state["name"] = "FROM-SNAPSHOT"
        await s.execute(
            update(models.EntityStateSnapshot)
            .where(models.EntityStateSnapshot.entity_id == mira)
            .values(state=state)
        )


async def test_worlds_at_several_times_equal_one_reading_each(db: Database) -> None:
    """M4-02: the shots of an episode read the ledger once."""
    uid, mira = await _setup(db)
    wanted = [story_pos(12, 2, 1), story_pos(1, 1), story_pos(0), story_pos(12, 1, 9), 0]
    async with db.session() as s:
        p = Projector(s)
        worlds = await p.worlds(uid, wanted)
        assert await p.worlds(uid, []) == {}
        for pos in wanted:
            assert worlds[pos] == await p.world(uid, at=pos)
    assert [bool(worlds[pos].entity(mira).conditions) for pos in wanted] == [True] + [False] * 4


async def test_state_changes_between_episodes(db: Database) -> None:
    uid, mira = await _setup(db)
    async with db.session() as s:
        p = Projector(s)
        ep11 = await p.entity_state(uid, mira, at=end_of_episode(11))
        ep12 = await p.entity_state(uid, mira, at=end_of_episode(12))
        latest = await p.entity_state(uid, mira)
    assert ep11.visible_conditions == [] and ep11.outfit == "uniform"
    assert [c.side for c in ep12.visible_conditions] == ["left"]
    assert latest == ep12


async def test_snapshot_is_used_and_equivalent(db: Database) -> None:
    uid, mira = await _setup(db)
    async with db.session() as s:
        assert await Projector(s).save_snapshots(uid, end_of_episode(11)) == 1
    async with db.session() as s:
        p = Projector(s)
        with_snap = await p.entity_state(uid, mira, at=end_of_episode(12))
        without = await p.entity_state(uid, mira, at=end_of_episode(12), use_snapshots=False)
        assert with_snap == without

    await _poison_snapshot(db, mira)
    async with db.session() as s:
        p = Projector(s)
        assert (await p.entity_state(uid, mira, at=end_of_episode(12))).name == "FROM-SNAPSHOT"
        # before the snapshot's story time, it cannot be used
        assert (await p.entity_state(uid, mira, at=end_of_episode(0))).name == "Mira"
        # a branch forked after the snapshot may use it too
        await EventStore(s).create_branch(uid, "ep-13")
        assert (await p.entity_state(uid, mira, branch="ep-13")).name == "FROM-SNAPSHOT"


async def test_late_retroactive_event_invalidates_snapshot(db: Database) -> None:
    uid, mira = await _setup(db)
    async with db.session() as s:
        await Projector(s).save_snapshots(uid, end_of_episode(11))
    await _poison_snapshot(db, mira)
    async with db.session() as s:
        # decided now, but happening in episode 5: before the snapshot's story time
        await EventStore(s).append(
            uid,
            MAIN,
            [
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(5),
                    event=OutfitChanged(outfit_slug="rain-coat"),
                )
            ],
            source=SRC,
        )
    async with db.session() as s:
        state = await Projector(s).entity_state(uid, mira, at=end_of_episode(11))
    assert state.name == "Mira" and state.outfit == "rain-coat"


async def test_retcon_invalidates_snapshot_and_hides_event(db: Database) -> None:
    uid, mira = await _setup(db)
    async with db.session() as s:
        await Projector(s).save_snapshots(uid, end_of_episode(12))
        events = await EventStore(s).read(uid, MAIN, types=["ConditionChanged"])
    await _poison_snapshot(db, mira)
    async with db.session() as s:
        await EventStore(s).append(
            uid,
            MAIN,
            [
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(13),
                    event=Retcon(supersedes=events[0].id, reason="bandage was on Gus"),
                )
            ],
            source=SRC,
        )
    async with db.session() as s:
        state = await Projector(s).entity_state(uid, mira)
    assert state.name == "Mira" and state.visible_conditions == []


async def test_world_projection_on_a_branch(db: Database) -> None:
    uid, mira = await _setup(db)
    async with db.session() as s:
        store = EventStore(s)
        await store.create_branch(uid, "ep-14")
        await store.append(
            uid,
            "ep-14",
            [
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(14, 1),
                    event=OutfitChanged(outfit_slug="pyjamas"),
                )
            ],
            source=SRC,
        )
    async with db.session() as s:
        p = Projector(s)
        assert (await p.world(uid, branch="ep-14")).entity(mira).outfit == "pyjamas"
        assert (await p.world(uid)).entity(mira).outfit == "uniform"
