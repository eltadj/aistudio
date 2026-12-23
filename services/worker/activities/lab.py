"""Activities of LabGenerationWorkflow: thin wrappers over `studio_core.lab.runner`.

A domain error leaves an activity as an ApplicationError typed with its class name (the
names errors.py keeps stable for retry policies), non-retryable unless the error says a new
attempt may help, with details the workflow writes into `generations.error`: the provider's
normalised code when there is one (`content_policy`), else the error's code.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import UUID

from temporalio import activity
from temporalio.exceptions import ApplicationError

from studio_core.crashes import report_crash
from studio_core.errors import ProviderError, StudioError
from studio_core.lab.orchestration import (
    LAB_COLLECT,
    LAB_FINISH,
    LAB_POLL,
    LAB_PREPARE,
    LAB_RUN,
    LAB_SETTLE,
    LAB_SUBMIT,
    GenerationFailure,
    PreparedGeneration,
)
from studio_core.lab.runner import Ending, GenerationRunner


def failure_of(exc: StudioError) -> GenerationFailure:
    retryable = exc.is_retryable if isinstance(exc, ProviderError) else exc.retryable
    code = exc.extra.get("provider_code") or exc.code
    return GenerationFailure(code=str(code), message=exc.detail, retryable=retryable)


async def _beat(every_s: float) -> None:
    while True:
        activity.heartbeat()
        await asyncio.sleep(every_s)


@asynccontextmanager
async def alive() -> AsyncIterator[None]:
    """Says that a long step goes on, when its workflow waits to hear it (ST-30)."""
    within = activity.info().heartbeat_timeout if activity.in_activity() else None
    if not within:
        yield
        return
    beating = asyncio.create_task(_beat(within.total_seconds() / 4))
    try:
        yield
    finally:
        beating.cancel()


async def guarded[T](step: Callable[[], Awaitable[T]]) -> T:
    try:
        async with alive():
            return await step()
    except StudioError as exc:
        failure = failure_of(exc)
        raise ApplicationError(
            exc.detail,
            failure.to_json(),
            type=type(exc).__name__,
            non_retryable=not failure.retryable,
        ) from exc
    except Exception as exc:  # nobody expected it: Temporal tries again, a person should know
        report_crash(exc)
        raise


class LabActivities:
    def __init__(self, runner: GenerationRunner) -> None:
        self.runner = runner

    def all(self) -> list[Callable[..., object]]:
        return [
            self.prepare,
            self.submit,
            self.poll,
            self.collect,
            self.run,
            self.settle,
            self.finish,
        ]

    @activity.defn(name=LAB_PREPARE)
    async def prepare(self, generation_id: str) -> PreparedGeneration:
        return await guarded(lambda: self.runner.prepare(UUID(generation_id)))

    @activity.defn(name=LAB_SUBMIT)
    async def submit(self, generation_id: str) -> None:
        await guarded(lambda: self.runner.submit(UUID(generation_id)))

    @activity.defn(name=LAB_POLL)
    async def poll(self, generation_id: str) -> bool:
        return await guarded(lambda: self.runner.poll(UUID(generation_id)))

    @activity.defn(name=LAB_COLLECT)
    async def collect(self, generation_id: str) -> int:
        return await guarded(lambda: self.runner.collect(UUID(generation_id)))

    @activity.defn(name=LAB_RUN)
    async def run(self, generation_id: str) -> int:
        return await guarded(lambda: self.runner.run(UUID(generation_id)))

    @activity.defn(name=LAB_SETTLE)
    async def settle(self, generation_id: str) -> None:
        await guarded(lambda: self.runner.settle(UUID(generation_id)))

    @activity.defn(name=LAB_FINISH)
    async def finish(
        self, generation_id: str, status: Ending, failure: GenerationFailure | None
    ) -> None:
        await guarded(lambda: self.runner.finish(UUID(generation_id), status, failure))
