"""LLM contract used by agents and executors: one call in, one validated Pydantic object out.

Callers never pick a concrete client: they receive an `LLMClient` (FakeLLM in tests, the
Anthropic client behind BudgetGuard in production) and pass the model name from settings.

An answer that does not validate raises `LLMOutputInvalid`, which still carries the usage
and cost of the call (it was billed) and the errors to send back to the model.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from studio_core.config import LLMEstimateConfig, LLMPrice
from studio_core.errors import ProviderError

_MILLION = Decimal(1_000_000)


class LLMImage(BaseModel):
    """An image sent with a call (vision). `label` names it in logs and traces."""

    model_config = ConfigDict(frozen=True)

    media_type: str = Field(pattern=r"^image/(jpeg|png|webp|gif)$")
    data: bytes = Field(repr=False)
    label: str = ""

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


class LLMCall(BaseModel):
    """What is sent to the model. `purpose` names the caller ("lint.forbidden_action")."""

    model_config = ConfigDict(frozen=True)

    purpose: str
    model: str
    system: str
    prompt: str
    max_tokens: int = Field(default=1024, gt=0)
    images: tuple[LLMImage, ...] = ()  # placed before the prompt, in this order
    effort: str | None = None  # output_config.effort when the model takes one
    timeout_s: float | None = None  # the longest wait; None: the client's own
    # False: the schema is written in `system`, too large for the API (`answer_schema.written`).
    constrained: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


@dataclass(frozen=True)
class LLMResult[T: BaseModel]:
    output: T
    model: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    request_id: str | None = None
    cost_usd: float = 0.0  # what the call was billed, for BudgetGuard.settle; 0 = unknown


class LLMOutputInvalid(ProviderError):
    """The model answered, but not with what the schema asks. The call was billed."""

    code = "llm_output_invalid"
    title = "Invalid model answer"

    def __init__(
        self,
        detail: str,
        *,
        errors: list[str],
        raw: str,
        model: str,
        usage: LLMUsage,
        cost_usd: float = 0.0,
        request_id: str | None = None,
    ) -> None:
        super().__init__(detail, retryable=False)
        self.errors = errors
        self.raw = raw
        self.model = model
        self.usage = usage
        self.cost_usd = cost_usd
        self.request_id = request_id


class LLMClient(Protocol):
    async def structured[T: BaseModel](self, call: LLMCall, schema: type[T]) -> LLMResult[T]:
        """Return the model's answer validated against `schema`.

        Raises LLMOutputInvalid when the answer does not validate, ProviderError /
        RateLimited / ProviderUnavailable on transport failures and ContentPolicyViolation
        when the model declines.
        """
        ...


def validation_errors(exc: ValidationError) -> list[str]:
    """Pydantic errors as short lines a model (or a person) can act on: `path: message`."""
    lines = []
    for error in exc.errors(include_url=False):
        path = ".".join(str(p) for p in error["loc"]) or "(answer)"
        lines.append(f"{path}: {error['msg']}")
    return lines


def _read_json(text: str) -> Any:
    """The JSON of an answer, alone or inside a code fence or a sentence."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if not 0 <= start < end:
            raise
        return json.loads(text[start : end + 1], strict=False)


def parse_answer[T: BaseModel](
    text: str,
    schema: type[T],
    *,
    model: str,
    usage: LLMUsage,
    cost_usd: float,
    request_id: str | None,
) -> T:
    """Validate a JSON answer, or raise LLMOutputInvalid with what to fix."""
    try:
        return schema.model_validate(_read_json(text))
    except json.JSONDecodeError as exc:
        errors = [f"(answer): not valid JSON ({exc.msg} at character {exc.pos})"]
    except ValidationError as exc:
        errors = validation_errors(exc)
    raise LLMOutputInvalid(
        f"{schema.__name__}: " + "; ".join(errors),
        errors=errors,
        raw=text,
        model=model,
        usage=usage,
        cost_usd=cost_usd,
        request_id=request_id,
    )


def cost_of(price: LLMPrice, usage: LLMUsage) -> Decimal:
    """What `usage` costs at `price` (USD per million tokens)."""
    return (
        Decimal(usage.input_tokens) * price.input
        + Decimal(usage.output_tokens) * price.output
        + Decimal(usage.cache_read_tokens) * price.cache_read
        + Decimal(usage.cache_write_tokens) * price.cache_write
    ) / _MILLION


def estimate_tokens(call: LLMCall, config: LLMEstimateConfig) -> int:
    """Input tokens of `call`, guessed from its text and images (before it is sent)."""
    chars = len(call.system) + len(call.prompt)
    return int(chars / config.chars_per_token) + len(call.images) * config.tokens_per_image


def estimate_cost(call: LLMCall, price: LLMPrice, config: LLMEstimateConfig) -> Decimal:
    """The most `call` can cost: its guessed input, and all of `max_tokens` as output."""
    usage = LLMUsage(input_tokens=estimate_tokens(call, config), output_tokens=call.max_tokens)
    return cost_of(price, usage)
