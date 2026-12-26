"""M1-04: change set lifecycle, approval rules, lint gate and concurrent application."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass

import pytest
from sqlalchemy import func, select

from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import InvalidInput, InvalidStateTransition
from studio_core.ir import story_pos
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import (
    AnomalyRecorded,
    CoreAttributeSet,
    EntityCreated,
    EpisodePublished,
    EventOp,
    FactDeclared,
    OutfitChanged,
    Retcon,
    SurfaceAttributeSet,
)
from studio_core.ledger.lint import LintFinding, LintSubject
from studio_core.ledger.store import MAIN, EventStore, create_universe

pytestmark = pytest.mark.integration
EP14 = "ep-14"


@dataclass
class World:
    universe_id: uuid.UUID
    mira: uuid.UUID
    gus: uuid.UUID


@pytest.fixture
async def world(db: Database) -> World:
    mira, gus = uuid.uuid4(), uuid.uuid4()
    async with db.session() as s:
        u = await create_universe(s, slug="moon", name="Moon Laundromat")
        cs = await ChangeSetService(s).propose(
            u.id,
            MAIN,
            [
                EventOp(
                    subject_id=mira,
                    story_pos=0,
                    event=EntityCreated(
                        kind="character", slug="mira", name="Mira", core={"eyes": "green"}
                    ),
                ),
                EventOp(
                    subject_id=gus,
                    story_pos=0,
                    event=EntityCreated(kind="creature", slug="gus", name="Gus"),
                ),
            ],
            author_kind="human",
            author="creator@example.com",
            summary="founding cast",
        )
        assert cs.status == "applied"
        await EventStore(s).create_branch(u.id, EP14)
    return World(u.id, mira, gus)


def outfit(entity: uuid.UUID, slug: str) -> EventOp:
    return EventOp(
        subject_id=entity, story_pos=story_pos(14, 1), event=OutfitChanged(outfit_slug=slug)
    )


async def count_events(db: Database, universe_id: uuid.UUID) -> int:
    async with db.session() as s:
        stmt = (
            select(func.count())
            .select_from(models.Event)
            .where(models.Event.universe_id == universe_id)
        )
        return int((await s.execute(stmt)).scalar_one())


async def test_agent_change_on_episode_branch_is_applied_directly(
    db: Database, world: World
) -> None:
    async with db.session() as s:
        cs = await ChangeSetService(s).propose(
            world.universe_id,
            EP14,
            [outfit(world.mira, "pyjamas")],
            author_kind="agent",
            author="showrunner",
            summary="Mira in pyjamas",
        )
        assert cs.status == "applied" and cs.decided_at is not None
        events = await EventStore(s).read(world.universe_id, EP14, own_only=True)
    assert [e.type for e in events] == ["OutfitChanged"]
    assert events[0].change_set_id == cs.id
    assert events[0].source == {"kind": "agent", "ref": "showrunner", "change_set": str(cs.id)}


async def test_core_attribute_waits_for_human_approval(db: Database, world: World) -> None:
    core = EventOp(
        subject_id=world.mira,
        story_pos=story_pos(14, 2),
        event=CoreAttributeSet(attr="eyes", value="blue"),
    )
    async with db.session() as s:
        cs = await ChangeSetService(s).propose(
            world.universe_id,
            EP14,
            [core],
            author_kind="agent",
            author="showrunner",
            summary="eyes",
        )
        assert cs.status == "awaiting_approval"
        report = ChangeSetService.report_of(cs)
        assert report.approval_reasons == ["op 0 changes an identity core (CoreAttributeSet)"]
        cs_id = cs.id
    before = await count_events(db, world.universe_id)

    async with db.session() as s:
        cs = await ChangeSetService(s).approve(cs_id, reviewer="creator@example.com", note="ok")
        assert cs.status == "applied"
        review = (
            await s.execute(select(models.Review).where(models.Review.item_id == cs_id))
        ).scalar_one()
    assert (review.item_type, review.verdict, review.reviewer) == (
        "change_set",
        "accept",
        "creator@example.com",
    )
    assert await count_events(db, world.universe_id) == before + 1


async def test_agent_writes_to_main_need_approval_but_human_writes_do_not(
    db: Database, world: World
) -> None:
    async with db.session() as s:
        svc = ChangeSetService(s)
        by_agent = await svc.propose(
            world.universe_id,
            MAIN,
            [outfit(world.gus, "scarf")],
            author_kind="agent",
            author="showrunner",
            summary="scarf",
        )
        assert by_agent.status == "awaiting_approval"
        core = EventOp(
            subject_id=world.gus, story_pos=0, event=CoreAttributeSet(attr="fur", value="grey")
        )
        by_human = await svc.propose(
            world.universe_id,
            MAIN,
            [core],
            author_kind="human",
            author="creator@example.com",
            summary="fur",
        )
        assert by_human.status == "applied"
        assert ChangeSetService.report_of(by_human).auto_approved_by == "creator@example.com"


@pytest.mark.parametrize(
    ("make_ops", "code"),
    [
        (
            lambda w: [
                {"story_pos": 1, "event": {"type": "OutfitChanged"}, "subject_id": str(w.mira)}
            ],
            "schema",
        ),
        (lambda w: [{"story_pos": 1, "event": {"type": "Teleported"}}], "schema"),
        (lambda w: [outfit(uuid.uuid4(), "coat")], "unknown_entity"),
        (lambda w: [EventOp(story_pos=1, event=EpisodePublished(branch=EP14))], "reserved_event"),
        (
            lambda w: [EventOp(story_pos=1, event=Retcon(supersedes=uuid.uuid4(), reason="x"))],
            "unknown_event",
        ),
        (
            lambda w: [
                EventOp(
                    subject_id=uuid.uuid4(),
                    story_pos=0,
                    event=EntityCreated(kind="prop", slug="mira", name="Mira bis"),
                )
            ],
            "slug_taken",
        ),
        (
            lambda w: [
                outfit(NEW_SOCK, "folded"),
                EventOp(
                    subject_id=NEW_SOCK,
                    story_pos=0,
                    event=EntityCreated(kind="prop", slug="red-sock", name="Red sock"),
                ),
            ],
            "unknown_entity",
        ),
    ],
    ids=[
        "missing-field",
        "unknown-type",
        "unknown-entity",
        "reserved",
        "unknown-retcon-target",
        "slug-taken",
        "created-later",
    ],
)
async def test_invalid_change_sets_are_reported_and_write_nothing(
    db: Database, world: World, make_ops, code
) -> None:  # type: ignore[no-untyped-def]
    before = await count_events(db, world.universe_id)
    async with db.session() as s:
        cs = await ChangeSetService(s).propose(
            world.universe_id,
            EP14,
            make_ops(world),
            author_kind="agent",
            author="showrunner",
            summary="bad",
        )
        assert cs.status == "invalid"
        report = ChangeSetService.report_of(cs)
        assert code in {e.code for e in report.errors}, report.to_text()
        assert report.to_text().startswith("- op ")
    assert await count_events(db, world.universe_id) == before


NEW_SOCK = uuid.uuid4()


async def test_entities_created_in_the_change_set_can_be_referenced_after_creation(
    db: Database, world: World
) -> None:
    sock = uuid.uuid4()
    async with db.session() as s:
        cs = await ChangeSetService(s).propose(
            world.universe_id,
            EP14,
            [
                EventOp(
                    subject_id=sock,
                    story_pos=story_pos(14),
                    event=EntityCreated(kind="prop", slug="red-sock", name="Red sock"),
                ),
                EventOp(
                    subject_id=sock,
                    story_pos=story_pos(14, 1),
                    event=SurfaceAttributeSet(attr="state", value="wet"),
                ),
            ],
            author_kind="agent",
            author="showrunner",
            summary="sock",
        )
        # Canon entry is a human decision in every mode (rule 11, L1-02).
        report = ChangeSetService.report_of(cs)
        assert cs.status == "awaiting_approval", report.to_text()
        assert report.approval_reasons == ["op 0 brings red-sock into the canon"]
        cs = await ChangeSetService(s).approve(cs.id, reviewer="creator@example.com")
        assert cs.status == "applied", ChangeSetService.report_of(cs).to_text()


async def test_concurrent_applications_on_same_subject_one_applied_one_conflicted(
    db: Database, world: World
) -> None:
    ids = []
    async with db.session() as s:
        svc = ChangeSetService(s)
        for slug in ("pyjamas", "raincoat"):
            cs = await svc.propose(
                world.universe_id,
                EP14,
                [outfit(world.mira, slug)],
                author_kind="agent",
                author=f"agent-{slug}",
                summary=slug,
                auto_apply=False,
            )
            assert cs.status == "approved"
            ids.append(cs.id)
        assert len({c.base_seq for c in [await svc.get(i) for i in ids]}) == 1

    async def apply(cs_id: uuid.UUID) -> str:
        async with db.session() as s:
            return (await ChangeSetService(s).apply(cs_id)).status

    statuses = await asyncio.gather(*(apply(i) for i in ids))
    assert sorted(statuses) == ["applied", "conflicted"]

    async with db.session() as s:
        svc = ChangeSetService(s)
        loser_id = next(i for i, st in zip(ids, statuses, strict=True) if st == "conflicted")
        loser = await svc.get(loser_id)
        conflicts = ChangeSetService.report_of(loser).conflicts
        assert [c.subject for c in conflicts] == [str(world.mira)]
        events = await EventStore(s).read(world.universe_id, EP14, own_only=True)
    assert len(events) == 1


async def test_concurrent_applications_on_different_subjects_both_apply(
    db: Database, world: World
) -> None:
    ids = []
    async with db.session() as s:
        svc = ChangeSetService(s)
        for who in (world.mira, world.gus):
            cs = await svc.propose(
                world.universe_id,
                EP14,
                [outfit(who, "hat")],
                author_kind="agent",
                author="a",
                summary="hat",
                auto_apply=False,
            )
            ids.append(cs.id)

    async def apply(cs_id: uuid.UUID) -> str:
        async with db.session() as s:
            return (await ChangeSetService(s).apply(cs_id)).status

    assert await asyncio.gather(*(apply(i) for i in ids)) == ["applied", "applied"]


async def test_stale_base_seq_touching_same_subject_is_invalid(db: Database, world: World) -> None:
    async with db.session() as s:
        svc = ChangeSetService(s)
        base = await EventStore(s).head_seq(world.universe_id, EP14)
        await svc.propose(
            world.universe_id,
            EP14,
            [outfit(world.mira, "pyjamas")],
            author_kind="agent",
            author="a",
            summary="1",
        )
        stale = await svc.propose(
            world.universe_id,
            EP14,
            [outfit(world.mira, "coat")],
            author_kind="agent",
            author="b",
            summary="2",
            base_seq=base,
        )
        assert stale.status == "invalid"
        assert ChangeSetService.report_of(stale).conflicts[0].type == "OutfitChanged"
        fine = await svc.propose(
            world.universe_id,
            EP14,
            [outfit(world.gus, "coat")],
            author_kind="agent",
            author="b",
            summary="3",
            base_seq=base,
        )
        assert fine.status == "applied"
        with pytest.raises(InvalidInput):
            await svc.propose(
                world.universe_id,
                EP14,
                [outfit(world.gus, "x")],
                author_kind="agent",
                author="b",
                summary="4",
                base_seq=10**9,
            )


async def test_reject_records_reason_and_is_final(db: Database, world: World) -> None:
    core = EventOp(
        subject_id=world.mira,
        story_pos=story_pos(14),
        event=CoreAttributeSet(attr="eyes", value="red"),
    )
    async with db.session() as s:
        svc = ChangeSetService(s)
        cs = await svc.propose(
            world.universe_id, EP14, [core], author_kind="agent", author="a", summary="eyes"
        )
        with pytest.raises(InvalidInput):
            await svc.reject(cs.id, reviewer="creator@example.com", reason=" ")
        await svc.reject(cs.id, reviewer="creator@example.com", reason="Mira's eyes are green")
        assert cs.status == "rejected"
        with pytest.raises(InvalidStateTransition):
            await svc.approve(cs.id, reviewer="creator@example.com")
        with pytest.raises(InvalidStateTransition):
            await svc.apply(cs.id)
        review = (
            await s.execute(select(models.Review).where(models.Review.item_id == cs.id))
        ).scalar_one()
    assert review.verdict == "reject" and review.reasons == ["Mira's eyes are green"]


class StubLinter:
    def __init__(self, *findings: LintFinding) -> None:
        self.findings = list(findings)
        self.seen: list[LintSubject] = []

    async def lint(self, subject: LintSubject) -> list[LintFinding]:
        self.seen.append(subject)
        return self.findings


async def test_lint_blocker_is_invalid_unless_assumed(db: Database, world: World) -> None:
    blocker = LintFinding(
        rule_id="laundromat-six-dryers", severity="blocker", message="seven dryers", op_index=0
    )
    fact = EventOp(
        story_pos=story_pos(14, 3),
        event=FactDeclared(fact_id="dryer-7", statement="Dryer 7 exists", truth=True),
    )
    anomaly = EventOp(
        story_pos=story_pos(14, 3),
        event=AnomalyRecorded(rule_id="laundromat-six-dryers", description="dryer 7"),
    )
    async with db.session() as s:
        linter = StubLinter(blocker)
        svc = ChangeSetService(s, linter=linter)
        plain = await svc.propose(
            world.universe_id, EP14, [fact], author_kind="agent", author="a", summary="dryer 7"
        )
        assert plain.status == "invalid"
        assert [e.code for e in ChangeSetService.report_of(plain).errors] == ["lint_blocker"]
        assert linter.seen[0].text == "dryer 7"

        assumed = await svc.propose(
            world.universe_id,
            EP14,
            [fact, anomaly],
            author_kind="agent",
            author="a",
            summary="dryer 7",
        )
        assert assumed.status == "awaiting_approval"
        report = ChangeSetService.report_of(assumed)
        assert report.assumed_rules == ["laundromat-six-dryers"]
        assert "blocker rule laundromat-six-dryers" in report.approval_reasons[0]

        minor = ChangeSetService(
            s, linter=StubLinter(blocker.model_copy(update={"severity": "medium"}))
        )
        warned = await minor.propose(
            world.universe_id, EP14, [fact], author_kind="agent", author="a", summary="dryer"
        )
        assert warned.status == "applied"
        assert ChangeSetService.report_of(warned).lint[0].severity == "medium"


async def test_concurrent_proposals_on_one_branch_do_not_deadlock(
    db: Database, world: World
) -> None:
    async def propose(slug: str) -> str:
        async with db.session() as s:
            cs = await ChangeSetService(s).propose(
                world.universe_id,
                EP14,
                [outfit(world.mira, slug)],
                author_kind="agent",
                author=slug,
                summary=slug,
            )
            if cs.status == "applied":
                return cs.status
            # Refused at its validation, or later, when another one landed in between: the same
            # reason either way.
            assert cs.status in ("invalid", "conflicted")
            assert ChangeSetService.report_of(cs).conflicts
            return "conflicted"

    for _ in range(3):
        statuses = await asyncio.gather(*(propose(f"outfit-{i}") for i in range(4)))
        assert "applied" in statuses and set(statuses) <= {"applied", "conflicted"}
