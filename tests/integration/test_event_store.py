"""M1-02: EventStore append/read with branches."""

from __future__ import annotations

import uuid

import pytest

from studio_core.db.session import Database
from studio_core.errors import InvalidInput, InvalidStateTransition
from studio_core.ir import story_pos
from studio_core.ledger.events import (
    ConditionChanged,
    EntityCreated,
    EventOp,
    OutfitChanged,
    Retcon,
    SurfaceAttributeSet,
)
from studio_core.ledger.store import MAIN, EventStore, create_universe

pytestmark = pytest.mark.integration
SRC = {"kind": "human", "ref": "test"}


async def _universe(db: Database) -> tuple[uuid.UUID, uuid.UUID]:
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
                )
            ],
            source=SRC,
        )
    return u.id, mira


def _outfit(mira: uuid.UUID, ep: int, outfit: str) -> EventOp:
    return EventOp(
        subject_id=mira, story_pos=story_pos(ep, 1), event=OutfitChanged(outfit_slug=outfit)
    )


async def test_branch_sees_main_up_to_base_seq_plus_its_own(db: Database) -> None:
    uid, mira = await _universe(db)
    async with db.session() as s:
        store = EventStore(s)
        await store.append(uid, MAIN, [_outfit(mira, 1, "uniform")], source=SRC)
        branch = await store.create_branch(uid, "ep-14")
        assert branch.base_seq == await store.head_seq(uid, MAIN)
    async with db.session() as s:
        store = EventStore(s)
        late_main = await store.append(uid, MAIN, [_outfit(mira, 13, "rain-coat")], source=SRC)
        on_branch = await store.append(uid, "ep-14", [_outfit(mira, 14, "pyjamas")], source=SRC)

    async with db.session() as s:
        store = EventStore(s)
        main_view = [e.event for e in await store.read(uid, MAIN)]
        branch_view = await store.read(uid, "ep-14")
        assert [type(e).__name__ for e in main_view] == [
            "EntityCreated",
            "OutfitChanged",
            "OutfitChanged",
        ]
        assert late_main[0].id not in {e.id for e in branch_view}
        assert on_branch[0].id in {e.id for e in branch_view}
        assert [getattr(e.event, "outfit_slug", None) for e in branch_view] == [
            None,
            "uniform",
            "pyjamas",
        ]
        # the branch head is its own last event; main does not see branch events
        assert await store.head_seq(uid, "ep-14") == on_branch[0].seq
        assert on_branch[0].id not in {e.id for e in await store.read(uid, MAIN)}
        assert await store.entity_visible(uid, "ep-14", mira)


async def test_reads_are_in_story_order_and_filterable(db: Database) -> None:
    uid, mira = await _universe(db)
    async with db.session() as s:
        store = EventStore(s)
        # decided in this order, but story order differs
        await store.append(
            uid,
            MAIN,
            [
                _outfit(mira, 12, "uniform"),
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(12, 2),
                    event=ConditionChanged(condition="bandage", body_part="hand", side="left"),
                ),
                _outfit(mira, 5, "rain-coat"),
            ],
            source=SRC,
        )
    async with db.session() as s:
        store = EventStore(s)
        events = await store.read(uid, MAIN, subject_id=mira, from_pos=story_pos(1))
        assert [e.story_pos for e in events] == sorted(e.story_pos for e in events)
        assert [e.type for e in events] == ["OutfitChanged", "OutfitChanged", "ConditionChanged"]
        only = await store.read(uid, MAIN, types=["ConditionChanged"])
        assert len(only) == 1 and only[0].event.side == "left"  # type: ignore[union-attr]
        upto = await store.read(uid, MAIN, to_pos=story_pos(11), subject_id=mira)
        assert [e.type for e in upto] == ["EntityCreated", "OutfitChanged"]
        newest = await store.read(uid, MAIN, order="seq_desc", limit=1)
        assert newest[0].type == "OutfitChanged" and newest[0].story_pos == story_pos(5, 1)
        assert all(e.source["kind"] == "human" for e in events)


async def test_append_is_transactional(db: Database) -> None:
    uid, mira = await _universe(db)
    with pytest.raises(InvalidInput, match="slug 'mira'"):
        async with db.session() as s:
            await EventStore(s).append(
                uid,
                MAIN,
                [
                    _outfit(mira, 2, "uniform"),
                    EventOp(
                        subject_id=uuid.uuid4(),
                        story_pos=0,
                        event=EntityCreated(kind="character", slug="mira", name="Mira bis"),
                    ),
                ],
                source=SRC,
            )
    async with db.session() as s:
        events = await EventStore(s).read(uid, MAIN)
        assert [e.type for e in events] == ["EntityCreated"]  # nothing from the failed batch


async def test_closed_branches_refuse_writes(db: Database) -> None:
    uid, mira = await _universe(db)
    async with db.session() as s:
        store = EventStore(s)
        await store.create_branch(uid, "ep-3")
        await store.set_branch_status(uid, "ep-3", "merged")
    with pytest.raises(InvalidStateTransition):
        async with db.session() as s:
            await EventStore(s).append(uid, "ep-3", [_outfit(mira, 3, "x")], source=SRC)


async def test_retcon_on_main_marks_the_superseded_event(db: Database) -> None:
    uid, mira = await _universe(db)
    async with db.session() as s:
        store = EventStore(s)
        (wrong,) = await store.append(
            uid,
            MAIN,
            [
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(2),
                    event=SurfaceAttributeSet(attr="hair", value="blue"),
                )
            ],
            source=SRC,
        )
        (retcon,) = await store.append(
            uid,
            MAIN,
            [
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(2),
                    event=Retcon(supersedes=wrong.id, reason="typo"),
                )
            ],
            source=SRC,
        )
    async with db.session() as s:
        assert (await EventStore(s).get_event(wrong.id)).superseded_by == retcon.id
