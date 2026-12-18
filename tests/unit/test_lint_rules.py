"""M1-05: rule parsing, count invariants, rendering, FakeLLM and lint config (no database)."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel

from studio_core.config import LintConfig, load_lint_config
from studio_core.errors import ConfigError, InvalidInput, ProviderError
from studio_core.ledger.events import ConditionChanged, EventOp, Moved
from studio_core.ledger.lint.render import render_op, render_story, story_entity_ids
from studio_core.ledger.lint.rules import (
    StageInvariantRule,
    count_invariant,
    count_violations,
    parse_rules,
)
from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import LLMCall
from tests.factories import GUS, LAUNDROMAT, MIRA, story

DEMO = yaml.safe_load(Path("config/demo/moon_laundromat.yaml").read_text(encoding="utf-8"))


def test_demo_rules_parse() -> None:
    rules = parse_rules(DEMO)
    assert [r.kind for r in rules] == [
        "forbidden_action",
        "stage_invariant",
        "proportion",
        "derived",
    ]


@pytest.mark.parametrize(
    "rules",
    [
        [{"id": "x", "kind": "forbidden_action", "subject": "gus", "actions": ["climb"]}],
        [{"id": "x", "kind": "teleport"}],
        [{"id": "x", "kind": "derived"}, {"id": "x", "kind": "derived"}],
        [{"id": "Bad Id", "kind": "derived"}],
    ],
    ids=["ref-without-kind", "unknown-kind", "duplicate-id", "bad-id"],
)
def test_invalid_rules_are_refused(rules: list[dict[str, object]]) -> None:
    with pytest.raises(InvalidInput):
        parse_rules({"rules": rules})


DRYERS = StageInvariantRule(
    id="six-dryers",
    location="location:laundromat",
    statement="There are exactly six dryers.",
    aliases=["sécheuse"],
)


def test_count_statement_is_understood() -> None:
    inv = count_invariant(DRYERS)
    assert inv is not None and inv.count == 6 and inv.nouns == ("dryer", "sécheuse")
    vague = DRYERS.model_copy(update={"statement": "The dryers are always warm."})
    assert count_invariant(vague) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Gus grimpe sur la sécheuse 7.", ["sécheuse 7"]),
        ("She opens dryer #8", ["dryer #8"]),
        ("the 7th dryer hums", ["7th dryer"]),
        ("Seven dryers spin at once.", ["Seven dryers"]),
        ("sept sécheuses tournent", ["sept sécheuses"]),
        ("la sécheuse n°9 est en panne", ["sécheuse n°9"]),
        ("Mira loads dryer 3 and dryer 6.", []),
        ("Six dryers, as always.", []),
        ("une sécheuse grince", []),
    ],
)
def test_count_violations(text: str, expected: list[str]) -> None:
    inv = count_invariant(DRYERS)
    assert inv is not None
    assert count_violations(inv, text) == expected


def test_render_ops_and_story() -> None:
    names = {MIRA.entity_id: "Mira", LAUNDROMAT.entity_id: "Moon Laundromat"}

    def name(entity_id: uuid.UUID | None) -> str:
        return names.get(entity_id, "?") if entity_id else "nowhere"

    bandage = EventOp(
        subject_id=MIRA.entity_id,
        story_pos=1,
        event=ConditionChanged(condition="bandage", body_part="hand", side="left"),
    )
    assert render_op(bandage, name) == "Mira gains bandage on the left hand"
    moved = EventOp(
        subject_id=MIRA.entity_id,
        story_pos=1,
        event=Moved(location_id=LAUNDROMAT.entity_id, mark="door"),
    )
    assert render_op(moved, name) == "Mira goes to Moon Laundromat (mark door)"

    s = story(summary="Gus grimpe sur la sécheuse 7.")
    text = render_story(s)
    assert "Gus grimpe sur la sécheuse 7." in text and "MIRA (whispered): That's the sock!" in text
    assert story_entity_ids(s) == {MIRA.entity_id, GUS.entity_id, LAUNDROMAT.entity_id}


class Verdict(BaseModel):
    violated: bool
    confidence: float


async def test_fake_llm_scripting() -> None:
    llm = FakeLLM().on(
        purpose="a", contains=["gus", "GRIMPE"], respond={"violated": True, "confidence": 0.9}
    )
    llm.on(respond=lambda call: Verdict(violated=False, confidence=len(call.prompt) / 100))
    hit = await llm.structured(
        LLMCall(purpose="a", model="m", system="s", prompt="Gus grimpe"), Verdict
    )
    assert hit.output.violated and hit.model == "m"
    miss = await llm.structured(
        LLMCall(purpose="b", model="m", system="s", prompt="Gus grimpe"), Verdict
    )
    assert not miss.output.violated and miss.output.confidence == 0.1
    assert len(llm.calls) == 2 and len(llm.calls_for("a")) == 1

    with pytest.raises(ProviderError):
        await FakeLLM().structured(LLMCall(purpose="a", model="m", system="s", prompt="x"), Verdict)


def test_lint_config_file_and_overrides(tmp_path: Path) -> None:
    config = load_lint_config(Path("config"))
    assert 0 < config.llm_min_confidence <= 1
    assert config.with_overrides({"llm_min_confidence": 0.9}).llm_min_confidence == 0.9
    with pytest.raises(ConfigError):
        config.with_overrides({"llm_min_confidence": 3})
    with pytest.raises(ConfigError):
        load_lint_config(tmp_path)
    assert isinstance(config, LintConfig)
