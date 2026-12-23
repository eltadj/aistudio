"""A validated LLM call through BudgetGuard, with attempts (docs/plan.md, section 14, step 3).

Each attempt reserves its most expensive case (guessed input, all of `max_tokens` out) and
settles at what it was billed, invalid answers included. An answer that fails the schema
or the caller's `check` is sent back with its errors; after `max_attempts` the action fails
with `AgentOutputInvalid` (RFC 9457, 502) listing them. A retryable provider error (rate
limit, outage) is retried within the same attempts, its reservation released; any other
error (budget, content policy, refused request) stops at once.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

from pydantic import BaseModel, ValidationError

from studio_core.config import LLMConfig
from studio_core.errors import AgentOutputInvalid, ProviderError
from studio_core.logging import get_logger
from studio_core.providers.answer_schema import fitted
from studio_core.providers.budget import TOKENS, BudgetGuard, LedgerScope
from studio_core.providers.llm import (
    LLMCall,
    LLMClient,
    LLMOutputInvalid,
    LLMResult,
    LLMUsage,
    cost_of,
    estimate_cost,
    estimate_tokens,
    validation_errors,
)

log = get_logger("agents.structured")
_LEDGER_STEP = Decimal("0.0001")  # cost_ledger.usd has 4 decimals


class CheckFailed(ValueError):
    """Raised by a `check` with the lines to send back to the model."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class AgentRun[U]:
    output: U
    model: str
    attempts: int
    cost_usd: Decimal  # every attempt, as settled in cost_ledger
    usage: LLMUsage
    trace_id: str


def billed(config: LLMConfig, model: str, usage: LLMUsage, reported_usd: float) -> Decimal:
    """What to settle: the cost the client reported, else the usage at llm.yaml's price;
    rounded up to the ledger's step so that a billed call never records 0."""
    usd = Decimal(str(reported_usd)) if reported_usd > 0 else cost_of(config.price(model), usage)
    return usd.quantize(_LEDGER_STEP, rounding=ROUND_CEILING)


def with_feedback(prompt: str, raw: str | None, errors: list[str]) -> str:
    if raw is None:
        return prompt
    listed = "\n".join(f"- {e}" for e in errors)
    return (
        f"{prompt}\n\n<previous_answer>\n{raw}\n</previous_answer>\n"
        f"<errors>\n{listed}\n</errors>\n"
        "Your previous answer was rejected for the errors above. "
        "Answer again with the same schema, every error fixed."
    )


def _add(a: LLMUsage, b: LLMUsage) -> LLMUsage:
    return LLMUsage(
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        cache_read_tokens=a.cache_read_tokens + b.cache_read_tokens,
        cache_write_tokens=a.cache_write_tokens + b.cache_write_tokens,
    )


def estimate_call(call: LLMCall, config: LLMConfig, schema: type[BaseModel]) -> Decimal:
    """What one attempt of `call` reserves, for an answer of that schema."""
    sent = fitted(call, schema, config.schemas)
    return estimate_cost(sent, config.price(call.model), config.estimate)


async def run_structured[T: BaseModel, U](
    llm: LLMClient,
    budget: BudgetGuard,
    config: LLMConfig,
    call: LLMCall,
    schema: type[T],
    *,
    check: Callable[[T], U],
    what: str,
    max_attempts: int,
    scope: LedgerScope = "lab",
    episode_id: uuid.UUID | None = None,
    autopilot_run_id: uuid.UUID | None = None,
) -> AgentRun[U]:
    """Call until `check(answer)` passes, at most `max_attempts` times. `what` names the
    expected answer in the final error ("a profile"). An episode's agent spends on the
    episode's budget (`scope="episode"`), an Autopilot run's call on its envelope."""
    trace_id = str(call.metadata.get("trace_id") or uuid.uuid4())
    spent = Decimal(0)
    usage = LLMUsage()
    raw: str | None = None
    errors: list[str] = []
    call = fitted(call, schema, config.schemas)
    for attempt in range(1, max_attempts + 1):
        attempt_call = call.model_copy(
            update={
                "prompt": with_feedback(call.prompt, raw, errors),
                "metadata": {**call.metadata, "trace_id": trace_id, "attempt": attempt},
            }
        )
        reserve_usd = estimate_call(attempt_call, config, schema)
        units = estimate_tokens(attempt_call, config.estimate) + attempt_call.max_tokens
        result: LLMResult[T] | None = None
        try:
            async with budget.spend(
                provider=call.model,
                usd=reserve_usd,
                units=units,
                unit=TOKENS,
                scope=scope,
                episode_id=episode_id,
                autopilot_run_id=autopilot_run_id,
            ) as spend:
                try:
                    result = await llm.structured(attempt_call, schema)
                except LLMOutputInvalid as exc:
                    cost = billed(config, exc.model, exc.usage, exc.cost_usd)
                    spend.record(cost, units=exc.usage.total_tokens)
                    spent += cost
                    usage = _add(usage, exc.usage)
                    raw, errors = exc.raw, exc.errors
                else:
                    cost = billed(config, result.model, result.usage, result.cost_usd)
                    spend.record(cost, units=result.usage.total_tokens)
                    spent += cost
                    usage = _add(usage, result.usage)
        except ProviderError as exc:
            if not exc.is_retryable or attempt == max_attempts:
                raise
            log.warning("agent.retrying", purpose=call.purpose, attempt=attempt, code=exc.code)
            continue
        if result is None:
            log.warning(
                "agent.invalid_answer", purpose=call.purpose, attempt=attempt, errors=errors
            )
            continue
        try:
            output = check(result.output)
        except (CheckFailed, ValidationError) as exc:
            raw = result.output.model_dump_json()
            errors = exc.errors if isinstance(exc, CheckFailed) else validation_errors(exc)
            log.warning("agent.check_failed", purpose=call.purpose, attempt=attempt, errors=errors)
            continue
        log.info(
            "agent.answered",
            purpose=call.purpose,
            attempts=attempt,
            cost_usd=str(spent),
            trace_id=trace_id,
        )
        return AgentRun(
            output=output,
            model=result.model,
            attempts=attempt,
            cost_usd=spent,
            usage=usage,
            trace_id=trace_id,
        )
    raise AgentOutputInvalid(
        f"Claude did not return {what} after {max_attempts} attempts: " + "; ".join(errors),
        attempts=max_attempts,
        errors=errors,
        cost_usd=str(spent),
        trace_id=trace_id,
    )


class EpisodeLLM:
    """An `LLMClient` that pays each of its calls on an episode's budget: for a service that
    calls Claude by itself (the rules of the canon that need reading)."""

    def __init__(
        self, llm: LLMClient, budget: BudgetGuard, config: LLMConfig, episode_id: uuid.UUID
    ) -> None:
        self.llm = llm
        self.budget = budget
        self.config = config
        self.episode_id = episode_id

    async def structured[T: BaseModel](self, call: LLMCall, schema: type[T]) -> LLMResult[T]:
        call = fitted(call, schema, self.config.schemas)
        async with self.budget.spend(
            provider=call.model,
            usd=estimate_call(call, self.config, schema),
            units=estimate_tokens(call, self.config.estimate) + call.max_tokens,
            unit=TOKENS,
            scope="episode",
            episode_id=self.episode_id,
        ) as spend:
            try:
                result = await self.llm.structured(call, schema)
            except LLMOutputInvalid as exc:
                spend.record(
                    billed(self.config, exc.model, exc.usage, exc.cost_usd),
                    units=exc.usage.total_tokens,
                )
                raise
            spend.record(
                billed(self.config, result.model, result.usage, result.cost_usd),
                units=result.usage.total_tokens,
            )
            return result
