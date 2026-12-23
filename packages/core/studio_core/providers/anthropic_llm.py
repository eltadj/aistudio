"""The production `LLMClient`: Claude through the official Anthropic SDK.

One call is one Messages request with a JSON-schema output (`output_config.format`; a schema
too large for the API is written in the instructions instead, `answer_schema`), the
system prompt cached (`cache_control`), images first in the user turn. The answer is
validated here, so an invalid one raises `LLMOutputInvalid` with its usage and cost.

Never called by tests (rule 1): they use FakeLLM, and the unit tests of this module answer
through a mock transport. Every call reaches it through BudgetGuard (rule 2,
`studio_core.agents.structured`); the SDK's own retries are off, so each attempt is
reserved and counted there.
"""

from __future__ import annotations

import base64
import re
from typing import Any

import anthropic
from pydantic import BaseModel

from studio_core.config import LLMConfig
from studio_core.errors import (
    ContentPolicyViolation,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)
from studio_core.logging import get_logger
from studio_core.providers.answer_schema import written
from studio_core.providers.llm import (
    LLMCall,
    LLMOutputInvalid,
    LLMResult,
    LLMUsage,
    cost_of,
    parse_answer,
)

log = get_logger("llm.anthropic")
# What the API says of a schema it cannot compile: no code of its own, only these words.
_TOO_LARGE = re.compile(r"grammar is too large|too complex|schema.*compil|compil.*schema", re.I)


class SchemaTooLarge(ProviderError):
    """The API cannot compile the schema of the answer. Nothing was billed."""

    retryable = False


def strict_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """The schema as structured outputs take it (every object closed, unsupported
    constraints moved to descriptions and checked here instead)."""
    return anthropic.transform_schema(schema.model_json_schema())


class AnthropicLLM:
    def __init__(self, client: anthropic.AsyncAnthropic, config: LLMConfig) -> None:
        self.client = client
        self.config = config
        self._too_large: set[type[BaseModel]] = set()  # refused once: not tried again

    @classmethod
    def from_api_key(
        cls, api_key: str, config: LLMConfig, *, timeout_s: float = 120.0
    ) -> AnthropicLLM:
        return cls(
            anthropic.AsyncAnthropic(api_key=api_key, max_retries=0, timeout=timeout_s), config
        )

    def request(self, call: LLMCall, schema: type[BaseModel]) -> dict[str, Any]:
        """The Messages request for `call` (also what a trace records, images aside)."""
        content: list[dict[str, Any]] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": image.media_type,
                    "data": base64.standard_b64encode(image.data).decode("ascii"),
                },
            }
            for image in call.images
        ]
        content.append({"type": "text", "text": call.prompt})
        output_config: dict[str, Any] = {}
        if call.constrained:
            output_config["format"] = {"type": "json_schema", "schema": strict_schema(schema)}
        if call.effort is not None:
            output_config["effort"] = call.effort
        request: dict[str, Any] = {
            "model": call.model,
            "max_tokens": call.max_tokens,
            "system": [
                {"type": "text", "text": call.system, "cache_control": {"type": "ephemeral"}}
            ],
            "messages": [{"role": "user", "content": content}],
        }
        if output_config:
            request["output_config"] = output_config
        return request

    async def _send(self, call: LLMCall, schema: type[BaseModel]) -> anthropic.types.Message:
        try:
            message: anthropic.types.Message = await self.client.messages.create(
                **self.request(call, schema),
                timeout=anthropic.NOT_GIVEN if call.timeout_s is None else call.timeout_s,
            )
            return message
        except anthropic.RateLimitError as exc:
            raise RateLimited(f"Anthropic rate limit: {exc.message}") from exc
        except anthropic.BadRequestError as exc:
            too_large = call.constrained and _TOO_LARGE.search(exc.message)
            raise (SchemaTooLarge if too_large else ProviderError)(
                f"Anthropic refused the request ({exc.status_code}): {exc.message}",
                retryable=False,
            ) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise ProviderUnavailable(
                    f"Anthropic unavailable ({exc.status_code}): {exc.message}"
                ) from exc
            raise ProviderError(
                f"Anthropic refused the request ({exc.status_code}): {exc.message}",
                retryable=False,
            ) from exc
        except (anthropic.APIConnectionError, anthropic.APITimeoutError) as exc:
            raise ProviderUnavailable(f"cannot reach Anthropic: {exc}") from exc

    async def structured[T: BaseModel](self, call: LLMCall, schema: type[T]) -> LLMResult[T]:
        price = self.config.price(call.model)  # refuse an unpriced model before sending
        if schema in self._too_large:
            call = written(call, schema)
        try:
            message = await self._send(call, schema)
        except SchemaTooLarge:
            log.warning("llm.schema_too_large", purpose=call.purpose, schema=schema.__name__)
            self._too_large.add(schema)
            message = await self._send(written(call, schema), schema)

        usage = LLMUsage(
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            cache_read_tokens=message.usage.cache_read_input_tokens or 0,
            cache_write_tokens=message.usage.cache_creation_input_tokens or 0,
        )
        cost = float(cost_of(price, usage))
        request_id = message._request_id
        log.info(
            "llm.called",
            purpose=call.purpose,
            model=message.model,
            stop_reason=message.stop_reason,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            request_id=request_id,
        )
        text = "".join(block.text for block in message.content if block.type == "text")
        if message.stop_reason == "refusal":
            category = message.stop_details.category if message.stop_details else None
            raise ContentPolicyViolation(
                f"Claude declined this request{f' ({category})' if category else ''}",
                category=category,
            )
        if message.stop_reason == "max_tokens":
            raise LLMOutputInvalid(
                f"the answer was cut at max_tokens={call.max_tokens}",
                errors=[f"(answer): cut at {call.max_tokens} tokens; answer more briefly"],
                raw=text,
                model=message.model,
                usage=usage,
                cost_usd=cost,
                request_id=request_id,
            )
        output = parse_answer(
            text, schema, model=message.model, usage=usage, cost_usd=cost, request_id=request_id
        )
        return LLMResult(
            output=output, model=message.model, usage=usage, request_id=request_id, cost_usd=cost
        )
