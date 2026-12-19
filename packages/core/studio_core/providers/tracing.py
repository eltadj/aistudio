"""Traces of LLM calls (docs/plan.md, sections 14 and 18): prompt, images, tokens, cost,
latency and outcome of every call, grouped by trace (one Claude action, one agent turn).

`TracedLLM` wraps any `LLMClient`; `LangfuseTracer` sends to Langfuse's ingestion API.
A trace that cannot be sent is logged and dropped: it never fails the call.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from pydantic import BaseModel

from studio_core.errors import StudioError
from studio_core.logging import get_logger
from studio_core.providers.llm import LLMCall, LLMClient, LLMOutputInvalid, LLMResult, LLMUsage

log = get_logger("llm.trace")


@dataclass(frozen=True)
class GenerationEvent:
    """One LLM call as a trace shows it."""

    trace_id: str
    trace_name: str
    name: str  # the call's purpose
    model: str
    started_at: datetime
    ended_at: datetime
    input: dict[str, Any]
    output: Any
    usage: LLMUsage
    cost_usd: float
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class LLMTracer(Protocol):
    async def generation(self, event: GenerationEvent) -> None: ...


class NullTracer:
    async def generation(self, event: GenerationEvent) -> None:
        return None


class LangfuseTracer:
    """Posts a trace and its generation to `{host}/api/public/ingestion` (basic auth)."""

    def __init__(
        self,
        host: str,
        public_key: str,
        secret_key: str,
        *,
        http: httpx.AsyncClient | None = None,
        timeout_s: float = 3.0,
    ) -> None:
        self.url = host.rstrip("/") + "/api/public/ingestion"
        self.auth = httpx.BasicAuth(public_key, secret_key)
        self.http = http or httpx.AsyncClient(timeout=timeout_s)

    @staticmethod
    def batch(event: GenerationEvent) -> dict[str, Any]:
        def iso(at: datetime) -> str:
            return at.astimezone(UTC).isoformat().replace("+00:00", "Z")

        usage = event.usage
        generation: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "traceId": event.trace_id,
            "name": event.name,
            "startTime": iso(event.started_at),
            "endTime": iso(event.ended_at),
            "model": event.model,
            "input": event.input,
            "output": event.output,
            "usageDetails": {
                "input": usage.input_tokens,
                "output": usage.output_tokens,
                "cache_read_input_tokens": usage.cache_read_tokens,
                "cache_creation_input_tokens": usage.cache_write_tokens,
            },
            "costDetails": {"total": event.cost_usd},
            "metadata": event.metadata,
            "level": "ERROR" if event.error else "DEFAULT",
        }
        if event.error:
            generation["statusMessage"] = event.error
        return {
            "batch": [
                {
                    "id": str(uuid.uuid4()),
                    "type": "trace-create",
                    "timestamp": iso(event.started_at),
                    "body": {
                        "id": event.trace_id,
                        "name": event.trace_name,
                        "metadata": event.metadata,
                    },
                },
                {
                    "id": str(uuid.uuid4()),
                    "type": "generation-create",
                    "timestamp": iso(event.ended_at),
                    "body": generation,
                },
            ]
        }

    async def generation(self, event: GenerationEvent) -> None:
        try:
            response = await self.http.post(self.url, json=self.batch(event), auth=self.auth)
        except httpx.HTTPError as exc:
            log.warning("langfuse.unreachable", error=type(exc).__name__, trace_id=event.trace_id)
            return
        if response.status_code >= 300:
            log.warning("langfuse.refused", status=response.status_code, trace_id=event.trace_id)


def call_input(call: LLMCall) -> dict[str, Any]:
    """What a trace keeps of a call: the text, and each image by label and sha256."""
    return {
        "system": call.system,
        "prompt": call.prompt,
        "images": [
            {"label": i.label, "media_type": i.media_type, "sha256": i.sha256, "bytes": len(i.data)}
            for i in call.images
        ],
        "max_tokens": call.max_tokens,
        "effort": call.effort,
    }


class TracedLLM:
    """An `LLMClient` that traces every call of the client it wraps. The trace id and name
    come from `call.metadata` (`trace_id`, `trace_name`), else each call is its own trace."""

    def __init__(
        self,
        inner: LLMClient,
        tracer: LLMTracer,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.inner = inner
        self.tracer = tracer
        self.clock = clock

    async def structured[T: BaseModel](self, call: LLMCall, schema: type[T]) -> LLMResult[T]:
        started = self.clock()
        metadata = {k: v for k, v in call.metadata.items() if k not in ("trace_id", "trace_name")}
        trace_id = str(call.metadata.get("trace_id") or uuid.uuid4())
        trace_name = str(call.metadata.get("trace_name") or call.purpose)

        async def record(
            output: Any, usage: LLMUsage, cost: float, model: str, error: str | None
        ) -> None:
            await self.tracer.generation(
                GenerationEvent(
                    trace_id=trace_id,
                    trace_name=trace_name,
                    name=call.purpose,
                    model=model,
                    started_at=started,
                    ended_at=self.clock(),
                    input=call_input(call),
                    output=output,
                    usage=usage,
                    cost_usd=cost,
                    error=error,
                    metadata=metadata,
                )
            )

        try:
            result = await self.inner.structured(call, schema)
        except LLMOutputInvalid as exc:
            await record(exc.raw, exc.usage, exc.cost_usd, exc.model, "; ".join(exc.errors))
            raise
        except StudioError as exc:
            await record(None, LLMUsage(), 0.0, call.model, f"{exc.code}: {exc.detail}")
            raise
        await record(
            result.output.model_dump(mode="json"),
            result.usage,
            result.cost_usd,
            result.model,
            None,
        )
        return result
