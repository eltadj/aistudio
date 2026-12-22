"""L1-05: the Claude client (through a mock transport, never the network), traces, prompts
and the cost arithmetic of LLM calls."""

from __future__ import annotations

import base64
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import anthropic
import httpx
import httpx2
import pytest
from pydantic import BaseModel

from studio_core.agents.prompts import PromptLibrary
from studio_core.agents.structured import CheckFailed, billed, with_feedback
from studio_core.config import load_llm_config
from studio_core.errors import (
    ConfigError,
    ContentPolicyViolation,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)
from studio_core.ir.base import EntityRef
from studio_core.ir.prompt import MentionSegment, PromptDoc, RefSegment, TextSegment
from studio_core.lab.assist import marked_text, parse_marked
from studio_core.providers.anthropic_llm import AnthropicLLM
from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import (
    LLMCall,
    LLMImage,
    LLMOutputInvalid,
    LLMUsage,
    cost_of,
    estimate_cost,
    estimate_tokens,
)
from studio_core.providers.tracing import GenerationEvent, LangfuseTracer, TracedLLM
from studio_core.settings import AgentModels

ROOT = Path(__file__).resolve().parents[2]
CONFIG = load_llm_config(ROOT / "config")
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class Answer(BaseModel):
    title: str
    count: int


def call(**changes: Any) -> LLMCall:
    values: dict[str, Any] = {
        "purpose": "assist.test",
        "model": "claude-haiku-5-5",
        "system": "You describe images.",
        "prompt": "Describe it.",
        "max_tokens": 500,
        "effort": "low",
        "images": (LLMImage(media_type="image/png", data=PNG, label="image 1"),),
    }
    values.update(changes)
    return LLMCall(**values)


def message(text: str, *, stop: str = "end_turn", **usage: int) -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage.get("input", 1000),
            "output_tokens": usage.get("output", 200),
            "cache_read_input_tokens": usage.get("cache_read", 500),
            "cache_creation_input_tokens": 0,
        },
    }


class Claude:
    """An AnthropicLLM answering through a mock transport; `requests` keeps each body."""

    def __init__(self, *responses: httpx2.Response) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

        def handler(request: httpx2.Request) -> httpx2.Response:
            self.requests.append(json.loads(request.content))
            return self.responses.pop(0)

        client = anthropic.AsyncAnthropic(
            api_key="test-key",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )
        self.llm = AnthropicLLM(client, CONFIG)


def ok(body: dict[str, Any]) -> httpx2.Response:
    return httpx2.Response(200, json=body, headers={"request-id": "req_test"})


# ------------------------------------------------------------------ AnthropicLLM
async def test_a_call_is_one_messages_request_with_a_closed_schema_and_a_cached_system() -> None:
    claude = Claude(ok(message('{"title": "Mira", "count": 2}')))
    result = await claude.llm.structured(call(), Answer)

    assert result.output == Answer(title="Mira", count=2)
    assert result.request_id == "req_test"
    assert result.usage == LLMUsage(input_tokens=1000, output_tokens=200, cache_read_tokens=500)
    # Haiku 5.5: 0.1 $ in, 0.5 $ out, 0.01 $ cache read, per million tokens.
    assert result.cost_usd == pytest.approx((1000 * 0.1 + 200 * 0.5 + 500 * 0.01) / 1e6)

    sent = claude.requests[0]
    assert (sent["model"], sent["max_tokens"]) == ("claude-haiku-5-5", 500)
    assert sent["system"] == [
        {"type": "text", "text": "You describe images.", "cache_control": {"type": "ephemeral"}}
    ]
    image, text = sent["messages"][0]["content"]
    assert image["source"] == {
        "type": "base64",
        "media_type": "image/png",
        "data": base64.standard_b64encode(PNG).decode(),
    }
    assert text == {"type": "text", "text": "Describe it."}
    assert sent["output_config"]["effort"] == "low"
    schema = sent["output_config"]["format"]
    assert schema["type"] == "json_schema"
    assert schema["schema"]["additionalProperties"] is False
    assert set(schema["schema"]["required"]) == {"title", "count"}
    assert "metadata" not in sent  # nothing about the person is sent


async def test_an_invalid_answer_is_billed_and_says_what_to_fix() -> None:
    claude = Claude(ok(message('{"title": "Mira", "count": "two"}', output=40)))
    with pytest.raises(LLMOutputInvalid) as caught:
        await claude.llm.structured(call(), Answer)
    assert caught.value.errors == [
        "count: Input should be a valid integer, unable to parse string as an integer"
    ]
    assert caught.value.raw == '{"title": "Mira", "count": "two"}'
    assert caught.value.usage.output_tokens == 40
    assert caught.value.cost_usd > 0

    cut = Claude(ok(message('{"title": "Mi', stop="max_tokens")))
    with pytest.raises(LLMOutputInvalid, match="max_tokens=500"):
        await cut.llm.structured(call(), Answer)


@pytest.mark.parametrize(
    ("response", "error", "retryable"),
    [
        (
            httpx2.Response(
                429,
                json={
                    "type": "error",
                    "error": {"type": "rate_limit_error", "message": "slow down"},
                },
            ),
            RateLimited,
            True,
        ),
        (
            httpx2.Response(
                529,
                json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}},
            ),
            ProviderUnavailable,
            True,
        ),
        (
            httpx2.Response(
                400,
                json={
                    "type": "error",
                    "error": {"type": "invalid_request_error", "message": "bad"},
                },
            ),
            ProviderError,
            False,
        ),
    ],
)
async def test_provider_errors_are_normalised(
    response: httpx2.Response, error: type[ProviderError], retryable: bool
) -> None:
    claude = Claude(response)
    with pytest.raises(error) as caught:
        await claude.llm.structured(call(), Answer)
    assert caught.value.is_retryable is retryable


async def test_a_refusal_is_a_content_policy_violation_and_an_unpriced_model_is_never_sent() -> (
    None
):
    body = message("", stop="refusal")
    body["stop_details"] = {"type": "refusal", "category": "cyber", "explanation": None}
    claude = Claude(ok(body))
    with pytest.raises(ContentPolicyViolation, match="cyber"):
        await claude.llm.structured(call(), Answer)

    unpriced = Claude()
    with pytest.raises(ConfigError, match="no price"):
        await unpriced.llm.structured(call(model="claude-unknown"), Answer)
    assert unpriced.requests == []


# ------------------------------------------------------------------ FakeLLM
async def test_the_fake_raises_the_same_billed_error_on_an_invalid_answer() -> None:
    llm = FakeLLM(default={"title": "Mira"}, usd_per_1k_tokens=0.01)
    with pytest.raises(LLMOutputInvalid) as caught:
        await llm.structured(call(), Answer)
    assert caught.value.errors == ["count: Field required"]
    assert caught.value.cost_usd > 0 and caught.value.usage.input_tokens > 400  # the image


# ------------------------------------------------------------------ traces
async def test_langfuse_receives_the_trace_without_the_image_bytes() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(207, json={"successes": [], "errors": []})

    tracer = LangfuseTracer(
        "http://langfuse.test",
        "pk-test",
        "sk-test",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    answers = iter([{"title": "Mira"}, {"title": "Mira", "count": 2}])
    llm = TracedLLM(FakeLLM(lambda c: next(answers)), tracer)
    traced = call(metadata={"trace_id": "trace-1", "trace_name": "assist.test", "entity_id": "e1"})
    with pytest.raises(LLMOutputInvalid):
        await llm.structured(traced, Answer)
    await llm.structured(traced, Answer)

    assert [r.url.path for r in sent] == ["/api/public/ingestion"] * 2
    assert (
        sent[0].headers["authorization"] == "Basic " + base64.b64encode(b"pk-test:sk-test").decode()
    )
    failed, passed = (json.loads(r.content)["batch"] for r in sent)
    assert [e["type"] for e in passed] == ["trace-create", "generation-create"]
    assert passed[0]["body"] == {
        "id": "trace-1",
        "name": "assist.test",
        "metadata": {"entity_id": "e1"},
    }
    generation = passed[1]["body"]
    assert (generation["traceId"], generation["name"], generation["model"]) == (
        "trace-1",
        "assist.test",
        "claude-haiku-5-5",
    )
    assert generation["output"] == {"title": "Mira", "count": 2}
    assert generation["usageDetails"]["input"] > 0 and generation["level"] == "DEFAULT"
    image = generation["input"]["images"][0]
    assert image == {
        "label": "image 1",
        "media_type": "image/png",
        "sha256": LLMImage(media_type="image/png", data=PNG).sha256,
        "bytes": len(PNG),
    }
    assert base64.b64encode(PNG).decode() not in sent[1].content.decode()
    assert failed[1]["body"]["level"] == "ERROR"
    assert failed[1]["body"]["statusMessage"] == "count: Field required"


async def test_an_unreachable_langfuse_never_fails_the_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    tracer = LangfuseTracer(
        "http://langfuse.test",
        "pk",
        "sk",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    llm = TracedLLM(FakeLLM(default={"title": "Mira", "count": 1}), tracer)
    assert (await llm.structured(call(), Answer)).output.count == 1


def test_a_generation_event_maps_to_langfuse_usage_and_cost() -> None:
    from datetime import UTC, datetime

    at = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    batch = LangfuseTracer.batch(
        GenerationEvent(
            trace_id="t",
            trace_name="assist.x",
            name="assist.x",
            model="m",
            started_at=at,
            ended_at=at,
            input={},
            output=None,
            usage=LLMUsage(10, 20, 30, 40),
            cost_usd=0.5,
        )
    )["batch"][1]["body"]
    assert batch["usageDetails"] == {
        "input": 10,
        "output": 20,
        "cache_read_input_tokens": 30,
        "cache_creation_input_tokens": 40,
    }
    assert batch["costDetails"] == {"total": 0.5}
    assert batch["startTime"] == "2026-12-19T10:00:00Z"


# ------------------------------------------------------------------ costs
def test_costs_and_estimates_follow_llm_yaml() -> None:
    price = CONFIG.price("claude-opus-5-5")
    assert cost_of(price, LLMUsage(1_000_000, 1_000_000, 1_000_000, 1_000_000)) == Decimal("29.2")
    probe = call(model="claude-opus-5-5", system="x" * 35, prompt="y" * 35, max_tokens=1000)
    tokens = estimate_tokens(probe, CONFIG.estimate)
    assert tokens == 20 + CONFIG.estimate.tokens_per_image
    assert estimate_cost(probe, price, CONFIG.estimate) == (
        Decimal(tokens) * price.input + 1000 * price.output
    ) / Decimal(1_000_000)
    # What a settlement records: the reported cost, else the usage at the price, never 0.
    assert billed(CONFIG, "claude-haiku-5-5", LLMUsage(10, 10), 0.0) == Decimal("0.0001")
    assert billed(CONFIG, "claude-haiku-5-5", LLMUsage(), 0.01234) == Decimal("0.0124")


def test_every_assist_action_names_a_priced_agent_model() -> None:
    models = AgentModels()
    for action in CONFIG.assist.actions.values():
        CONFIG.price(models.for_agent(action.agent))
    with pytest.raises(ConfigError):
        models.for_agent("nobody")


# ------------------------------------------------------------------ prompts
def test_every_prompt_renders_and_a_missing_variable_is_a_config_error() -> None:
    prompts = PromptLibrary(ROOT / "agents" / "prompts")
    universe = {"name": "Moon Laundromat", "style": {"palette": "teal, rust"}, "bible": ""}
    for mode in ("director", "copilot", "autopilot"):
        system = prompts.render(
            "art_director.md", universe=universe, mode=mode, language_name="French"
        )
        assert "Moon Laundromat" in system and f"Mode: {mode}." in system
        assert "- palette: teal, rust" in system
    assert "view_yaw" in prompts.render("archivist.md", language_name="French")
    profile, place = (
        prompts.render(
            "assist/structure_profile.md",
            kind=kind,
            kind_label=kind,
            current=None,
            description="",
            images=2,
        )
        for kind in ("character", "location")
    )
    assert "(none: work from the images)" in profile and "2 image(s)" in profile
    # A place is asked for what never moves in it, a character for a face (ST-20).
    assert "silhouette, face" in profile and "architecture" not in profile
    assert "architecture, layout, materials" in place and "silhouette" not in place
    directions = prompts.render(
        "assist/location_directions.md",
        name="La Lavomatique",
        count=4,
        profile="",
        notes="la nuit",
        prompt_chars=(60, 600),
        language_name="French",
    )
    assert "Propose 4 directions for La Lavomatique" in directions and "la nuit" in directions
    assert "60 to 600 characters" in directions
    # The Autopilot's choice of a concept (L2-09): on what was asked, never a score.
    asked = {"count": 4, "name": "Arthur", "kind_label": "character", "description": "un gardien"}
    ranked = prompts.render(
        "assist/rank_concepts.md",
        **asked,
        logline="",
        traits=[("face", "round, bushy eyebrows")],
        palette=["teal", "rust"],
        donts=["glasses"],
        language_name="French",
    )
    assert "Rank 4 concept images of Arthur, a character" in ranked
    assert "- face: round, bushy eyebrows" in ranked and "- never: glasses" in ranked
    assert "un gardien" not in ranked and "Give no score" in ranked
    bare = prompts.render(
        "assist/rank_concepts.md",
        **asked,
        logline="",
        traits=[],
        palette=[],
        donts=[],
        language_name="French",
    )
    assert "- un gardien" in bare and "palette" not in bare
    voice = prompts.render(
        "assist/voice_brief.md",
        name="Zoé",
        kind_label="character",
        profile="",
        notes="",
        description_chars=(20, 1000),
        sample_chars=(100, 1000),
        language_name="French",
    )
    assert "20 to 1000 characters" in voice
    with pytest.raises(ConfigError, match="undefined"):
        prompts.render("archivist.md")
    with pytest.raises(ConfigError, match="missing"):
        prompts.render("nobody.md")


def test_feedback_carries_the_previous_answer_and_its_errors() -> None:
    assert with_feedback("Do it.", None, []) == "Do it."
    text = with_feedback("Do it.", '{"a": 1}', ["a: too small"])
    assert text.startswith('Do it.\n\n<previous_answer>\n{"a": 1}\n</previous_answer>')
    assert "- a: too small" in text


# ------------------------------------------------------------------ prompt markers
def test_a_prompt_goes_to_the_model_with_markers_and_comes_back_bound() -> None:
    zoe = MentionSegment(
        entity=EntityRef(entity_id="0190d4a4-6b1c-7000-8000-000000000001", slug="zoe"), label="Zoé"
    )
    sketch = RefSegment(asset_id="0190d4a4-6b1c-7000-8000-000000000002")
    doc = PromptDoc(segments=[zoe, TextSegment(text=" waves [[hi]] like "), sketch])
    assert marked_text(doc) == "[[zoe]] waves [ [hi] ] like [[ref:1]]"

    back = parse_marked(
        "Close-up of [[zoe]] waving, lit like [[ref:1]], rain.",
        mentions={"zoe": zoe},
        refs=[sketch.asset_id],
        language="en",
    )
    assert back.segments == [
        TextSegment(text="Close-up of "),
        zoe,
        TextSegment(text=" waving, lit like "),
        sketch,
        TextSegment(text=", rain."),
    ]
    with pytest.raises(CheckFailed) as caught:
        parse_marked(
            "[[gus]] and [[ref:2]]", mentions={"zoe": zoe}, refs=[sketch.asset_id], language="en"
        )
    assert caught.value.errors == [
        "text: [[gus]] is not a mention of the prompt (known: [[zoe]])",
        "text: [[ref:2]] is not one of the original images",
    ]
    with pytest.raises(CheckFailed, match="empty"):
        parse_marked("   ", mentions={}, refs=[], language="en")
