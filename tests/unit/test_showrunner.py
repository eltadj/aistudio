"""M5-04 and M5-05: the showrunner writes a script the canon allows, from a context pack that
never goes over its budget."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from studio_core.agents.context_pack import (
    CUT,
    AgentTask,
    Section,
    build_context_pack,
    truncate_by_priority,
)
from studio_core.agents.showrunner import Showrunner, WritingTask, cast_of
from studio_core.agents.tools import CanonReader, EpisodeSummary
from studio_core.compiler.script import ScriptDraft, ScriptInvalid, lower_script, story_ops
from studio_core.config import load_llm_config, load_production_config
from studio_core.db import models
from studio_core.errors import AgentOutputInvalid
from studio_core.ir import StoryIR, story_pos
from studio_core.ledger.lint.base import LintFinding
from studio_core.ledger.lint.rules import ForbiddenActionRule, StageInvariantRule
from studio_core.ledger.projections import (
    ActiveCondition,
    EntityState,
    Fact,
    OpenThread,
    Relationship,
    WorldState,
)
from studio_core.providers.fake import FakeLLM
from tests.factories import GUS, LAUNDROMAT, MIRA, RED_SOCK
from tests.unit.test_lowering import _Budget, agents

ROOT = Path(__file__).resolve().parents[2]
LLM = load_llm_config(ROOT / "config")
RULES = load_production_config(ROOT / "config").shots


def row(ref: Any, kind: str, name: str, description: str = "") -> models.Entity:
    return models.Entity(
        id=ref.entity_id, slug=ref.slug, kind=kind, name=name, description_short=description
    )


def canon(**changes: Any) -> CanonReader:
    """Moon Laundromat before episode 14."""
    entities = {
        "mira": row(MIRA, "character", "Mira", "girl, 12, yellow raincoat"),
        "gus": row(GUS, "creature", "Gus", "small round cleaning robot"),
        "laundromat": row(LAUNDROMAT, "location", "Moon Laundromat"),
        "red-sock": row(RED_SOCK, "prop", "red sock"),
    }
    states = {
        e.id: EntityState(entity_id=e.id, exists=True, kind=e.kind, slug=e.slug, name=e.name)
        for e in entities.values()
    }
    states[MIRA.entity_id] = states[MIRA.entity_id].model_copy(
        update={
            "core": {"eyes": "brown"},
            "outfit": "yellow-raincoat",
            "location_id": LAUNDROMAT.entity_id,
            "conditions": (
                ActiveCondition(condition="bandage", body_part="hand", side="left", since_pos=1),
            ),
        }
    )
    states[RED_SOCK.entity_id] = states[RED_SOCK.entity_id].model_copy(
        update={"holder_id": LAUNDROMAT.entity_id}
    )
    base: dict[str, Any] = {
        "number": 14,
        "world": WorldState(
            entities=states,
            facts={
                "gus-wheels": Fact(
                    fact_id="gus-wheels", statement="Gus rolls.", truth=True, declared_pos=0
                )
            },
            beliefs={f"{MIRA.entity_id}|gus-wheels": True},
            relationships={
                "r": Relationship(
                    a=MIRA.entity_id, b=GUS.entity_id, kind="trust", value=0.8, since_pos=1
                )
            },
            threads={
                "lost-red-sock": OpenThread(
                    thread_id="lost-red-sock",
                    setup="Mira's red sock vanishes from dryer 2.",
                    opened_pos=story_pos(3, 4),
                )
            },
        ),
        "entities": entities,
        "rules": [
            ForbiddenActionRule(
                id="gus-cannot-climb",
                subject="creature:gus",
                actions=["climb"],
                severity="blocker",
            ),
            StageInvariantRule(
                id="six-dryers",
                location="location:laundromat",
                statement="There are exactly six dryers.",
            ),
        ],
        "summaries": [
            EpisodeSummary(13, "The Key", "Gus finds a key in the lint trap.", True),
            EpisodeSummary(12, "The Cut", "Mira cuts her left hand on dryer 4.", True),
        ],
        "passages": [
            "A laundromat on the edge of a lunar colony, open at night.",
            "Episode 3: Mira's red sock vanishes from dryer 2.",
            "Episode 9: Gus sings an old song.",
        ],
        "outfits": {"mira": ["yellow-raincoat", "pyjama"]},
    }
    return CanonReader(**{**base, **changes})


def script(**changes: Any) -> dict[str, Any]:
    """The scarf: two beats, a line, three changes."""
    base: dict[str, Any] = {
        "title": "L’écharpe",
        "logline": "Gus retrouve la chaussette rouge, devenue une écharpe.",
        "scenes": [
            {
                "location": "laundromat",
                "time_of_day": "night",
                "weather": "",
                "beats": [
                    {
                        "id": None,
                        "purpose": "hook",
                        "summary": "Gus roule vers le bac des objets trouvés.",
                        "cast": ["gus"],
                        "dialogue": [],
                        "changes": [],
                    },
                    {
                        "id": None,
                        "purpose": "payoff",
                        "summary": "Mira reconnaît la chaussette.",
                        "cast": ["gus"],
                        "dialogue": [
                            {
                                "id": None,
                                "speaker": "mira",
                                "delivery": "whispered",
                                "text": "C’est ma chaussette !",
                            }
                        ],
                        "changes": [
                            {
                                "type": "prop",
                                "prop": "red-sock",
                                "to": "mira",
                                "becomes": None,
                                "description": "",
                            },
                            {"type": "fact", "fact_id": "sock-found", "statement": "Trouvée."},
                            {"type": "learns", "who": "mira", "fact_id": "sock-found"},
                            {
                                "type": "thread_pays_off",
                                "thread_id": "lost-red-sock",
                                "payoff": "Elle était dans le bac.",
                            },
                        ],
                    },
                ],
            }
        ],
    }
    return {**base, **changes}


def answer(**changes: Any) -> dict[str, Any]:
    return {"look_ups": [], "conflict": None, "script": None, "reply": "Voilà.", **changes}


def lowered(draft: dict[str, Any], current: StoryIR | None = None) -> StoryIR:
    reader = canon()
    return lower_script(
        ScriptDraft.model_validate(draft),
        number=14,
        target_seconds=45,
        aspect="9:16",
        known=cast_of(reader),
        config=RULES,
        outfits=reader.outfits,
        facts=reader.world.facts,
        threads=reader.world.threads,
        current=current,
    )


# ------------------------------------------------------------------ the context pack
@given(
    st.lists(st.lists(st.text(min_size=1, max_size=60), max_size=6), max_size=8),
    st.integers(200, 400),
)
def test_the_pack_never_goes_over_its_budget(contents: list[list[str]], budget: int) -> None:
    sections = [Section(f"S{n}", tuple(entries)) for n, entries in enumerate(contents)]
    pack = truncate_by_priority(sections, budget, 3.5)
    assert pack.tokens <= budget
    filled = [s.title for s in sections if s.entries]
    said = [*pack.kept, *([pack.cut] if pack.cut else []), *pack.dropped]
    assert said == filled  # every section accounted for, cut from the end


def test_the_least_important_goes_first() -> None:
    task = AgentTask("Moon Laundromat", "", 45, "9:16", "Gus et la chaussette rouge")
    whole = build_context_pack(task, canon(), LLM.production.context, 3.5)
    assert whole.cut is None and not whole.dropped
    assert whole.kept == (
        "The series",
        "Rules of the universe",
        "Who and what is in the story",
        "Open threads",
        "Last episodes",
        "Relationships",
        "Facts, and who knows them",
        "What else the canon says",
    )
    order: list[tuple[str, ...]] = []
    for budget in range(whole.tokens, 60, -20):
        config = LLM.production.context.model_copy(update={"budget_tokens": budget})
        pack = build_context_pack(task, canon(), config, 3.5)
        assert pack.tokens <= budget
        assert whole.kept[: len(pack.kept)] == pack.kept  # a prefix: priorities in order
        assert (CUT in pack.text) == (pack.kept != whole.kept)
        order.append(pack.kept)
    assert order == sorted(order, key=len, reverse=True)


def test_the_pack_says_how_everybody_is_now() -> None:
    task = AgentTask("Moon Laundromat", "", 45, "9:16", "Mira")
    text = build_context_pack(task, canon(), LLM.production.context, 3.5).text
    assert "mira (character): Mira, girl, 12, yellow raincoat" in text
    assert "never changes: eyes brown" in text
    assert "now: wears yellow-raincoat; bandage on the left hand; last seen at laundromat" in text
    assert "outfits with images: yellow-raincoat, pyjama" in text
    assert "gus-cannot-climb (blocker): gus never does this: climb" in text
    assert "lost-red-sock (since episode 3)" in text
    assert "gus-wheels: Gus rolls.; known by mira" in text


def test_a_large_canon_is_given_in_one_line_each() -> None:
    extras = {
        f"x{n}": models.Entity(
            id=uuid.uuid4(), slug=f"x{n}", kind="prop", name=f"Objet {n}", description_short=""
        )
        for n in range(20)
    }
    reader = canon()
    reader = canon(entities={**reader.entities, **extras})
    task = AgentTask("Moon Laundromat", "", 45, "9:16", "Mira et Gus")
    text = build_context_pack(task, reader, LLM.production.context, 3.5).text
    story_part, others = text.split("## Also in the canon")
    assert "never changes: eyes brown" in story_part
    assert "x7 (prop): Objet 7" in others
    assert "laundromat (location)" in others  # not named by the intent


# ------------------------------------------------------------------ the tools
def test_the_canon_answers_in_words_even_to_a_wrong_question() -> None:
    reader = canon()
    assert reader.ask("who_knows", "gus-wheels") == "gus-wheels: Gus rolls.; known by mira"
    assert "Facts of the canon: gus-wheels" in reader.ask("who_knows", "nope")
    assert reader.ask("props_at", "laundromat") == "red-sock, held by or lying at laundromat"
    assert "no location 'mira'" in reader.ask("props_at", "mira")
    assert "no entity 'bob'" in reader.ask("get_entity_state", "bob")
    assert reader.ask("episode_summary", "épisode 12").startswith("Episode 12, The Cut: Mira cuts")
    assert "Episodes written before: 12, 13" in reader.ask("episode_summary", "2")
    assert "six dryers" in reader.ask("list_rules", "laundromat")
    assert "climb" not in reader.ask("list_rules", "laundromat")
    found = reader.ask("search_canon", "red socks").splitlines()
    assert found[0] == "- Episode 3: Mira's red sock vanishes from dryer 2."
    assert reader.ask("search_canon", "zeppelin") == "nothing found"


# ------------------------------------------------------------------ the script
def test_a_draft_becomes_a_script_with_its_events() -> None:
    story = lowered(script())
    assert [b.beat_id for b in story.scenes[0].beats] == ["ep14.s1.b1", "ep14.s1.b2"]
    second = story.scenes[0].beats[1]
    assert [c.slug for c in second.cast] == ["gus", "mira"]  # whoever speaks is there
    assert second.dialogue[0].line_id == "ep14.s1.l1"
    assert story.threads_paid_off == ["lost-red-sock"]
    ops = list(story_ops(story))
    assert [op.event.type for op in ops] == [
        "PropTransferred",
        "FactDeclared",
        "KnowledgeGained",
        "ThreadPaidOff",
    ]
    assert {op.pos for op in ops} == {story_pos(14, 1, 2)}  # before the shots of the beat
    assert ops[0].subject_id == RED_SOCK.entity_id
    assert ops[0].source_ref == "script:beat ep14.s1.b2"


def test_a_beat_and_a_line_keep_their_id_when_the_script_is_rewritten() -> None:
    before = lowered(script())
    draft = script()
    [scene] = draft["scenes"]
    opening = {**scene["beats"][0], "summary": "Une nuit calme.", "id": None}
    first, second = scene["beats"]
    kept = {**second, "id": "ep14.s1.b2"}
    kept["dialogue"] = [{**second["dialogue"][0], "id": "ep14.s1.l1", "text": "Ma chaussette !"}]
    scene["beats"] = [opening, {**first, "id": "ep14.s1.b1"}, kept, {**first, "id": "ep14.s1.b1"}]
    after = lowered(draft, before)
    assert [b.beat_id for b in after.scenes[0].beats] == [
        "ep14.s1.b3",
        "ep14.s1.b1",
        "ep14.s1.b2",
        "ep14.s1.b4",  # an id is given once
    ]
    assert after.scenes[0].beats[2].dialogue[0].line_id == "ep14.s1.l1"


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"type": "outfit", "who": "mira", "outfit": "ballgown"}, "no images in 'ballgown'"),
        ({"type": "learns", "who": "mira", "fact_id": "nope"}, "no fact 'nope'"),
        ({"type": "thread_opens", "thread_id": "lost-red-sock", "setup": "x"}, "open already"),
        ({"type": "thread_pays_off", "thread_id": "x", "payoff": "x"}, "no open thread 'x'"),
        ({"type": "move", "who": "red-sock", "place": "laundromat"}, "'red-sock' is not a"),
        ({"type": "fact", "fact_id": "Not A Slug", "statement": "x"}, "fact_id: String should"),
    ],
)
def test_a_change_the_canon_does_not_allow_is_explained(change: dict[str, Any], said: str) -> None:
    draft = script()
    draft["scenes"][0]["beats"][0]["changes"] = [change]
    with pytest.raises(ScriptInvalid) as refused:
        lowered(draft)
    assert said in str(refused.value)
    assert "scene 1, beat 1, change 1" in str(refused.value)


def test_everything_wrong_is_said_at_once() -> None:
    draft = script(title=" ")
    draft["scenes"][0]["location"] = "moon"
    draft["scenes"][0]["beats"][0]["cast"] = ["bob"]
    with pytest.raises(ScriptInvalid) as refused:
        lowered(draft)
    assert len(refused.value.errors) == 3
    talkative = script()
    talkative["scenes"][0]["beats"][1]["dialogue"][0]["text"] = "bla " * 120
    with pytest.raises(ScriptInvalid, match="coupez-la en plusieurs"):
        lowered(talkative)


# ------------------------------------------------------------------ the agent
TASK = WritingTask(
    series="Moon Laundromat",
    logline="",
    number=14,
    target_seconds=45,
    aspect="9:16",
    intent="Gus retrouve la chaussette perdue de l'épisode 3.",
    style={"look": "flat 2D"},
)


def answers(*said: dict[str, Any]) -> tuple[FakeLLM, _Budget, Showrunner]:
    waiting = iter(said)
    llm, budget = FakeLLM(lambda call: next(waiting)), _Budget()
    return llm, budget, Showrunner(agents(llm, budget), max_turns=4)


async def test_a_scripted_conversation_gives_a_script_and_its_changes() -> None:
    look = {"tool": "get_entity_state", "argument": "red-sock"}
    bad = script()
    bad["scenes"][0]["location"] = "moon"
    llm, budget, showrunner = answers(
        answer(look_ups=[look, {"tool": "episode_summary", "argument": "3"}], reply=""),
        answer(script=bad),
        answer(script=script()),
    )
    episode = uuid.uuid4()
    assert showrunner.estimate(TASK, canon()).usd > Decimal("0.3")
    done = await showrunner.write(TASK, canon(), episode_id=episode)
    assert done.story is not None and done.story.title == "L’écharpe"
    assert len(list(story_ops(done.story))) == 4
    assert (done.turns, done.attempts, len(done.look_ups)) == (2, 3, 2)
    assert budget.scopes == [("episode", episode)] * 3

    first, second, third = llm.calls
    assert first.purpose == "production.write_story"
    assert first.timeout_s == LLM.production.timeout_s
    assert "Never invent past events" in first.system
    assert "## Open threads" in first.system
    assert "chaussette perdue" in first.prompt
    assert "> get_entity_state(red-sock)\nred-sock (prop): red sock" in second.prompt
    assert "'moon' is not a location of the canon (known: laundromat)" in third.prompt


async def test_a_script_the_canon_refuses_goes_back_once() -> None:
    llm, _, showrunner = answers(answer(script=script()), answer(script=script()))
    seen: list[StoryIR] = []

    async def lint(story: StoryIR) -> list[LintFinding]:
        seen.append(story)
        return [
            LintFinding(
                rule_id="gus-cannot-climb",
                severity="blocker",
                message="Gus never climbs",
                evidence="Gus grimpe",
            )
        ]

    done = await showrunner.write(TASK, canon(), episode_id=uuid.uuid4(), lint=lint)
    assert len(seen) == len(llm.calls) == 2
    assert 'gus-cannot-climb (blocker): Gus never climbs — "Gus grimpe"' in llm.calls[1].prompt
    assert [f.rule_id for f in done.findings] == ["gus-cannot-climb"]  # shown to the person


async def test_an_intent_against_the_canon_comes_back_with_two_ways_out() -> None:
    one = {"label": "a", "intent": "a"}
    clash = {"explanation": "Gus roule : il ne grimpe pas.", "options": [one]}
    fixed = {**clash, "options": [one, {"label": "b", "intent": "b"}]}
    llm, _, showrunner = answers(answer(conflict=clash), answer(conflict=fixed))
    done = await showrunner.write(TASK, canon(), episode_id=uuid.uuid4())
    assert done.story is None
    assert done.conflict is not None and len(done.conflict.options) == 2
    assert "exactly two ways out" in llm.calls[1].prompt


async def test_the_last_turn_has_to_answer() -> None:
    look = answer(look_ups=[{"tool": "open_threads", "argument": ""}], reply="")
    llm, _, showrunner = answers(*[look] * 6)
    with pytest.raises(AgentOutputInvalid, match="no more look-ups"):
        await showrunner.write(TASK, canon(), episode_id=uuid.uuid4())
    assert "You cannot look anything up any more" in llm.calls[3].prompt
    assert len(llm.calls) == 3 + LLM.production.max_attempts


async def test_a_question_needs_no_script() -> None:
    history: Sequence[dict[str, str]] = [{"role": "user", "text": "Bonjour"}]
    task = WritingTask(
        **{
            **TASK.__dict__,
            "write": False,
            "message": "Pourquoi ce titre ?",
            "current": lowered(script()),
            "history": history,
        }
    )
    llm, _, showrunner = answers(
        {**answer(reply="Parce que la chaussette est devenue écharpe."), "redo": None}
    )
    done = await showrunner.write(task, canon(), episode_id=uuid.uuid4())
    assert done.story is None and done.reply.startswith("Parce que")
    asked = llm.calls[0].prompt
    assert "[ep14.s1.b2] scene 1, laundromat, night (payoff)" in asked
    assert 'line ep14.s1.l1, mira (whispered): "C’est ma chaussette !"' in asked
    assert "Hand in a script only if they ask for one" in asked
