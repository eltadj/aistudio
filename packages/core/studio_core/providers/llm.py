"""LLM contract used by agents and executors: one call in, one validated Pydantic object out.

Callers never pick a concrete client: they receive an `LLMClient` (FakeLLM in tests, the
Anthropic client behind BudgetGuard in production) and pass the model name from settings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


class LLMCall(BaseModel):
    """What is sent to the model. `purpose` names the caller ("lint.forbidden_action")."""

    model_config = ConfigDict(frozen=True)

    purpose: str
    model: str
    system: str
    prompt: str
    max_tokens: int = Field(default=1024, gt=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class LLMResult[T: BaseModel]:
    output: T
    model: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    request_id: str | None = None
    cost_usd: float = 0.0  # what the call was billed, for BudgetGuard.settle


class LLMClient(Protocol):
    async def structured[T: BaseModel](self, call: LLMCall, schema: type[T]) -> LLMResult[T]:
        """Return the model's answer validated against `schema`.

        Raises ProviderError / RateLimited / ProviderUnavailable on transport failures and
        ContentPolicyViolation when the model declines.
        """
        ...
