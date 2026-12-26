"""ST-32: a schema too large for the API is written in the instructions; the answer is checked
here either way. Never the network: the client answers through a mock transport."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import BaseModel

from scripts.recorded_providers import recorded_claude
from studio_core.agents.showrunner import PanelAnswer, ShowrunnerAnswer
from studio_core.agents.structured import estimate_call
from studio_core.compiler.comparing import BoardDraft, FilmDraft
from studio_core.compiler.continuity import SheetDraft
from studio_core.compiler.lowering import ShotListDraft
from studio_core.compiler.script import ScriptDraft
from studio_core.config import load_llm_config
from studio_core.errors import AgentOutputInvalid, InvalidInput, ProviderError
from studio_core.lab import assist, chat
from studio_core.ledger.lint.linter import LintVerdict
from studio_core.perception.judge import JudgeAnswer
from studio_core.production.state import BuildProblem
from studio_core.providers.answer_schema import fitted, schema_text, shape_of, written
from studio_core.providers.anthropic_llm import AnthropicLLM
from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import LLMCall, LLMOutputInvalid

CONFIG = load_llm_config(Path(__file__).resolve().parents[2] / "config")
GRAMMAR = (
    "The compiled grammar is too large, which would cause performance issues. "
    "Simplify your tool schemas or reduce the number of strict tools."
)
SCRIPT = {
    "look_ups": [],
    "conflict": None,
    "script": {"title": "Le dernier bureau", "logline": "Leo rentre.", "scenes": []},
    "reply": "Leo rentre chez lui.",
}
CONSTRAINED: list[type[BaseModel]] = [
    ShotListDraft,
    SheetDraft,
    BoardDraft,
    FilmDraft,
    JudgeAnswer,
    LintVerdict,
    chat.ChatAnswer,
    assist.ProfileAnswer,
    assist.PromptAnswer,
    assist.TagAnswer,
    assist.VoiceAnswer,
    assist.DialogueAnswer,
    assist.IdentityAnswer,
    assist.DirectionsAnswer,
    assist.StyleDirectionsAnswer,
    assist.StyleGuideAnswer,
    assist.RankingAnswer,
]
# Beyond what the API compiles: in the instructions, checked here.
WRITTEN: list[type[BaseModel]] = [ShowrunnerAnswer, PanelAnswer]


def call(**changes: Any) -> LLMCall:
    values: dict[str, Any] = {
        "purpose": "production.write_story",
        "model": "claude-opus-5-5",
        "system": "You write scripts.",
        "prompt": "Write it.",
        "max_tokens": 16000,
        "effort": "medium",
    }
    return LLMCall(**{**values, **changes})


def claude(*answers: str | tuple[int, str]) -> tuple[AnthropicLLM, list[dict[str, Any]]]:
    """The client, answered in order by a text or a refusal, and the requests it sent."""
    left, sent = list(answers), list[dict[str, Any]]()

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        answer = left.pop(0)
        if isinstance(answer, tuple):
            error = {"type": "invalid_request_error", "message": answer[1]}
            return httpx2.Response(answer[0], json={"type": "error", "error": error})
        body = {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": answer}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 200},
        }
        return httpx2.Response(200, json=body)

    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicLLM(client, CONFIG), sent


def test_only_the_largest_answers_are_written_in_the_instructions() -> None:
    for schema in WRITTEN:
        assert not fitted(call(), schema, CONFIG.schemas).constrained, schema.__name__
    for schema in CONSTRAINED:
        assert fitted(call(), schema, CONFIG.schemas) == call(), (schema, shape_of(schema))
    # Every call is above: the actions of the configuration, the Lab's panel, the canon check.
    actions = [*CONFIG.assist.actions, *CONFIG.production.actions, "chat.lab", "lint"]
    assert len(CONSTRAINED) + len(WRITTEN) == len(actions)


def test_a_written_schema_says_everything_the_answer_must_follow() -> None:
    sent = fitted(call(), ShowrunnerAnswer, CONFIG.schemas)
    assert sent.system.startswith("You write scripts.\n\nThe schema of your answer\n<schema>")
    assert written(sent, ShowrunnerAnswer) == sent  # once
    told = json.loads(schema_text(ShowrunnerAnswer).split("\n")[1])
    script = told["$defs"]["ScriptDraft"]
    assert list(script["properties"]) == list(ScriptDraft.model_fields)  # a field called title
    assert script["additionalProperties"] is False and "title" not in script
    assert set(told["$defs"]) >= {"OutfitChange", "PropChange", "RuleException", "BeatDraft"}
    # Its price counts the schema: a reservation is what the call can cost at most.
    bare = estimate_call(call(), CONFIG, LintVerdict)
    assert bare < estimate_call(call(), CONFIG, ShowrunnerAnswer) < bare * 2


async def test_a_script_is_asked_without_a_compiled_schema_and_read_in_its_fence() -> None:
    said = json.dumps(SCRIPT, ensure_ascii=False)
    llm, sent = claude(f"```json\n{said}\n```", f"Voici le script :\n{said}", "pas de JSON")
    asked = fitted(call(), ShowrunnerAnswer, CONFIG.schemas)
    for _ in range(2):
        answer = (await llm.structured(asked, ShowrunnerAnswer)).output
        assert answer.script is not None and answer.script.title == "Le dernier bureau"
    assert sent[0]["output_config"] == {"effort": "medium"}
    assert "RuleException" in sent[0]["system"][0]["text"]
    with pytest.raises(LLMOutputInvalid, match="not valid JSON") as refused:
        await llm.structured(asked, ShowrunnerAnswer)
    assert refused.value.raw == "pas de JSON"  # sent back to Claude with what is wrong


async def test_a_schema_the_api_refuses_is_sent_again_written_then_always_so() -> None:
    said = json.dumps(SCRIPT)
    llm, sent = claude((400, GRAMMAR), said, said)
    for _ in range(2):
        assert (await llm.structured(call(), ShowrunnerAnswer)).output.reply
    first, again, later = sent
    assert first["output_config"]["format"]["type"] == "json_schema"
    assert "format" not in again["output_config"] and "<schema>" in again["system"][0]["text"]
    assert later == again

    # Another refusal is not about the schema: it is said, and not sent twice.
    llm, sent = claude((400, "Your credit balance is too low to access the Anthropic API."))
    with pytest.raises(ProviderError, match="credit balance"):
        await llm.structured(call(), ShowrunnerAnswer)
    assert len(sent) == 1


async def test_the_rehearsal_refuses_what_the_api_refuses() -> None:
    seen: list[LLMCall] = []

    def answer(asked: LLMCall) -> dict[str, Any]:
        seen.append(asked)
        return SCRIPT

    llm = recorded_claude(FakeLLM(answer), CONFIG, latency_s=0)
    assert (await llm.structured(call(), ShowrunnerAnswer)).output.reply  # refused, then written
    assert ShowrunnerAnswer in llm._too_large and len(seen) == 1
    with pytest.raises(LLMOutputInvalid, match="max_tokens=1024"):  # no room to think
        await llm.structured(call(max_tokens=1024), ShowrunnerAnswer)


@pytest.mark.parametrize(
    ("error", "title"),
    [
        (ProviderError(f"Anthropic refused the request (400): {GRAMMAR}"), "sous la forme"),
        (ProviderError("Your credit balance is too low"), "plus de crédit"),
        (ProviderError("Anthropic refused the request (400): messages.0: odd"), "inattendue"),
        (AgentOutputInvalid("Claude did not return a script after 3 attempts: x"), "utilisable"),
        (KeyError("beat"), "inattendue"),
    ],
)
def test_a_step_never_stops_on_the_raw_words_of_a_provider(error: Exception, title: str) -> None:
    problem = BuildProblem.of("script", error)
    assert problem.title is not None and title in problem.title and problem.hint
    assert problem.message  # kept, folded under « Détails techniques »


def test_what_the_studio_says_itself_is_shown_as_it_is() -> None:
    problem = BuildProblem.of("script", InvalidInput("Il faut un personnage au canon."))
    assert (problem.title, problem.message) == (None, "Il faut un personnage au canon.")
