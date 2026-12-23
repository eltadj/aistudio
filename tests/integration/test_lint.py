"""M1-05: canon lint over the demo universe, with the structured and llm executors (FakeLLM)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import update

from studio_core.config import load_lint_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import BudgetExceeded, ProviderError, RateLimited
from studio_core.ir import EntityRef, Placement, story_pos
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import (
    AnomalyRecorded,
    ConditionChanged,
    EntityCreated,
    EventOp,
    FactDeclared,
)
from studio_core.ledger.lint import LintSubject
from studio_core.ledger.lint.linter import UniverseLinter
from studio_core.ledger.store import MAIN, EventStore, create_universe
from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import LLMCall
from tests.factories import GUS, MIRA, shot, story

pytestmark = pytest.mark.integration
DEMO = yaml.safe_load(Path("config/demo/moon_laundromat.yaml").read_text(encoding="utf-8"))
CONFIG = load_lint_config(Path("config"))
MODEL = "lint-model"


def judge(call: LLMCall) -> dict[str, Any]:
    """A scripted judge: violated when the excerpt shows what the rule names."""
    excerpt = call.prompt.split("<<<", 1)[1].lower()
    if call.purpose == "lint.forbidden_action":
        hit = next((w for w in ("grimpe", "climbs") if w in excerpt), None)
        return {"violated": bool(hit), "evidence": "Gus grimpe" if hit else "", "confidence": 0.9}
    if call.purpose == "lint.derived":
        hit = "droite" in excerpt and "left hand" in call.prompt
        return {"violated": hit, "evidence": "main droite bandée" if hit else "", "confidence": 0.8}
    return {"violated": False, "confidence": 0.9}


@pytest.fixture
async def demo(db: Database) -> uuid.UUID:
    spec = DEMO["universe"]
    async with db.session() as s:
        u = await create_universe(
            s,
            slug=spec["slug"],
            name=spec["name"],
            bible_md=spec["bible_md"],
            config={"rules": DEMO["rules"]},
        )
        ops = []
        for e in DEMO["entities"]:
            kind, slug = e["ref"].split(":")
            created = EntityCreated(
                kind=kind,
                slug=slug,
                name=e["name"],
                description_short=e["description_short"],
                core=e.get("core", {}),
            )
            ops.append(EventOp(subject_id=uuid.UUID(e["id"]), story_pos=0, event=created))
        ops.append(
            EventOp(
                subject_id=MIRA.entity_id,
                story_pos=story_pos(12, 3),
                event=ConditionChanged(condition="bandage", body_part="hand", side="left"),
            )
        )
        cs = await ChangeSetService(s).propose(
            u.id, MAIN, ops, author_kind="human", author="seed", summary="demo"
        )
        assert cs.status == "applied"
        await EventStore(s).create_branch(u.id, "ep-14")
    return u.id


def linter(s: Any, llm: FakeLLM) -> UniverseLinter:
    return UniverseLinter(s, llm, model=MODEL, config=CONFIG)


async def test_gus_climbs_and_dryer_seven_are_flagged(db: Database, demo: uuid.UUID) -> None:
    llm = FakeLLM(judge)
    text = "Mira plie le linge. Gus grimpe sur la sécheuse 7 pour attraper la chaussette rouge."
    async with db.session() as s:
        findings = await linter(s, llm).lint(
            LintSubject(universe_id=demo, branch="ep-14", text=text)
        )
    by_rule = {f.rule_id: f for f in findings}
    assert set(by_rule) == {"gus-cannot-climb", "laundromat-six-dryers"}
    climb, dryer = by_rule["gus-cannot-climb"], by_rule["laundromat-six-dryers"]
    assert (climb.executor, climb.severity, climb.evidence) == ("llm", "blocker", "Gus grimpe")
    assert (dryer.executor, dryer.severity, dryer.evidence) == ("structured", "high", "sécheuse 7")
    call = llm.calls_for("lint.forbidden_action")[0]
    assert (
        call.model == MODEL
        and "Gus (character) must never do any of these: climb; jump onto shelf" in call.prompt
    )


async def test_a_draft_entity_is_not_read(db: Database, demo: uuid.UUID) -> None:
    """L1-01: lint reads the canon only; a draft (or candidate) Gus has no rule to break."""
    llm = FakeLLM(judge)
    text = "Gus grimpe sur la sécheuse 7."
    async with db.session() as s:
        await s.execute(
            update(models.Entity).where(models.Entity.id == GUS.entity_id).values(lifecycle="draft")
        )
        findings = await linter(s, llm).lint(
            LintSubject(universe_id=demo, branch="ep-14", text=text)
        )
    assert {f.rule_id for f in findings} == {"laundromat-six-dryers"}
    assert llm.calls_for("lint.forbidden_action") == []


async def test_a_rule_claude_cannot_read_is_said_and_never_loses_the_text(
    db: Database, demo: uuid.UUID
) -> None:
    """ST-33: the check comes after a script already paid for."""
    text = "Gus grimpe sur la sécheuse 7."
    subject = LintSubject(universe_id=demo, branch="ep-14", text=text)
    left: list[Any] = []

    def answer(call: LLMCall) -> dict[str, Any]:
        outcome = left.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome if outcome else judge(call)

    async with db.session() as s:
        # An answer cut short, then a good one: the rule is read.
        llm, left[:] = FakeLLM(answer), [{"violated": True}, {}]
        by_rule = {f.rule_id: f for f in await linter(s, llm).lint(subject)}
        assert by_rule["gus-cannot-climb"].severity == "blocker"
        first, again = llm.calls_for("lint.forbidden_action")
        assert first == again and first.effort == "low"
        assert first.max_tokens >= 4000  # it thinks before it answers

        # Never one: the other rules are checked, this one is left to the person.
        for outcomes, asked in (
            ([RateLimited("busy"), RateLimited("busy")], 2),
            ([ProviderError("Your credit balance is too low", retryable=False)], 1),
            ([BudgetExceeded("the episode's cap is reached")], 1),
        ):
            llm, left[:] = FakeLLM(answer), outcomes
            by_rule = {f.rule_id: f for f in await linter(s, llm).lint(subject)}
            assert set(by_rule) == {"gus-cannot-climb", "laundromat-six-dryers"}
            unread = by_rule["gus-cannot-climb"]
            assert (unread.severity, unread.executor) == ("low", "llm")
            assert unread.message.startswith("Claude n’a pas pu vérifier cette règle")
            assert len(llm.calls_for("lint.forbidden_action")) == asked


async def test_clean_text_and_out_of_scope_rules(db: Database, demo: uuid.UUID) -> None:
    llm = FakeLLM(judge)
    async with db.session() as s:
        lint = linter(s, llm)
        clean = await lint.lint(
            LintSubject(universe_id=demo, branch="ep-14", text="Gus dort près de la sécheuse 3.")
        )
        assert clean == [] and len(llm.calls_for("lint.forbidden_action")) == 1
        # Gus is neither named nor in the cast: no llm call for his rule
        alone = await lint.lint(
            LintSubject(universe_id=demo, branch="ep-14", text="Mira plie le linge.")
        )
    assert alone == [] and len(llm.calls_for("lint.forbidden_action")) == 1


async def test_derived_bandage_rule_reads_the_canon_at_story_time(
    db: Database, demo: uuid.UUID
) -> None:
    llm = FakeLLM(judge)
    text = "Mira lève sa main droite bandée."
    async with db.session() as s:
        lint = linter(s, llm)
        ep14 = await lint.lint(
            LintSubject(universe_id=demo, branch="ep-14", text=text, at=story_pos(14))
        )
        assert [f.rule_id for f in ep14] == ["mira-left-hand-bandage"]
        assert "Mira has bandage on the left hand" in llm.calls_for("lint.derived")[0].prompt
        ep11 = await lint.lint(
            LintSubject(universe_id=demo, branch="ep-14", text=text, at=story_pos(11))
        )
    assert ep11 == [] and len(llm.calls_for("lint.derived")) == 1


async def test_low_confidence_verdicts_are_dropped(db: Database, demo: uuid.UUID) -> None:
    unsure = FakeLLM(
        default={"violated": True, "evidence": "Gus", "confidence": CONFIG.llm_min_confidence / 2}
    )
    async with db.session() as s:
        findings = await linter(s, unsure).lint(
            LintSubject(universe_id=demo, branch="ep-14", text="Gus grimpe.")
        )
    assert findings == []


async def test_story_lint(db: Database, demo: uuid.UUID) -> None:
    async with db.session() as s:
        findings = await linter(s, FakeLLM(judge)).lint_story(
            demo, "ep-14", story(summary="Gus grimpe sur la sécheuse 7.")
        )
    assert {f.rule_id for f in findings} == {"gus-cannot-climb", "laundromat-six-dryers"}


async def test_change_set_gate_uses_the_linter(db: Database, demo: uuid.UUID) -> None:
    climb = EventOp(
        story_pos=story_pos(14, 1),
        event=FactDeclared(fact_id="gus-on-shelf", statement="Gus grimpe sur l'étagère."),
    )
    assume = EventOp(
        story_pos=story_pos(14, 1),
        event=AnomalyRecorded(rule_id="gus-cannot-climb", description="magnetic boots"),
    )
    async with db.session() as s:
        svc = ChangeSetService(s, linter=linter(s, FakeLLM(judge)))
        blocked = await svc.propose(
            demo, "ep-14", [climb], author_kind="agent", author="showrunner", summary="shelf"
        )
        assert blocked.status == "invalid"
        report = ChangeSetService.report_of(blocked)
        assert report.errors[0].code == "lint_blocker" and report.lint[0].op_index == 0
        assumed = await svc.propose(
            demo,
            "ep-14",
            [climb, assume],
            author_kind="agent",
            author="showrunner",
            summary="shelf",
        )
        assert assumed.status == "awaiting_approval"


async def test_shots_are_linted_one_by_one(db: Database, demo: uuid.UUID) -> None:
    """M4-02: a rule broken by a shot names the shot, as does an entity not in the canon yet."""
    fine = shot(1).model_copy(update={"description": "Mira folds the laundry by dryer 3."})
    broken = shot(2).model_copy(update={"description": "Gus climbs on dryer 7."})
    stranger = EntityRef(entity_id=uuid.uuid4(), slug="stranger")
    unknown = shot(3).model_copy(update={"placements": [Placement(entity=stranger)]})
    async with db.session() as s:
        lint = linter(s, FakeLLM(judge))
        assert await lint.lint_shots(demo, "ep-14", []) == []
        assert await lint.lint_shots(demo, "ep-14", [fine]) == []
        found = await lint.lint_shots(demo, "ep-14", [fine, broken, unknown])
    assert sorted((f.shot_id, f.finding.rule_id) for f in found if f.shot_id) == [
        ("ep14.sh02", "laundromat-six-dryers"),
        ("ep14.sh03", "not-in-canon-yet"),
    ]
    # The judge's evidence is not a passage of a shot: the finding is about the whole.
    assert [f.finding.rule_id for f in found if f.shot_id is None] == ["gus-cannot-climb"]
