"""Activities of LabAutopilotWorkflow and of `amend`: thin wrappers over
`studio_core.lab.autopilot`, one database session each."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity

from services.worker.activities.lab import guarded
from studio_core.deps import StudioDeps
from studio_core.errors import ConfigError
from studio_core.lab.autopilot import AutopilotService, amend_queued
from studio_core.lab.orchestration import (
    AUTOPILOT_DECIDE,
    AUTOPILOT_FINISH,
    AUTOPILOT_THINK,
    LAB_AMEND,
    AutopilotDecision,
    AutopilotReport,
)


class AutopilotActivities:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    def all(self) -> list[Callable[..., object]]:
        return [self.decide, self.think, self.finish, self.amend]

    def _service(self, session: AsyncSession) -> AutopilotService:
        deps = self.deps
        if deps.presets is None or deps.ui is None:
            raise ConfigError("the Lab's configuration was not given to this process")
        return AutopilotService(
            session,
            generations=deps.generations(session),
            assets=deps.assets(session),
            assist=deps.assist(session),
            budget=deps.guard,
            presets=deps.presets,
            ui=deps.ui,
            capsules=deps.capsules,
            embedder=deps.embedder,
        )

    @activity.defn(name=AUTOPILOT_DECIDE)
    async def decide(self, run_id: str, report: AutopilotReport) -> AutopilotDecision:
        async def step() -> AutopilotDecision:
            async with self.deps.db.session() as session:
                return await self._service(session).decide(UUID(run_id), report)

        return await guarded(step)

    @activity.defn(name=AUTOPILOT_THINK)
    async def think(self, run_id: str, key: str) -> None:
        async def step() -> None:
            async with self.deps.db.session() as session:
                await self._service(session).think(UUID(run_id), key)

        await guarded(step)

    @activity.defn(name=AUTOPILOT_FINISH)
    async def finish(self, run_id: str) -> None:
        async def step() -> None:
            async with self.deps.db.session() as session:
                await self._service(session).finish(UUID(run_id))

        await guarded(step)

    @activity.defn(name=LAB_AMEND)
    async def amend(self, generation_ids: list[str], instruction: str) -> int:
        presets = self.deps.presets
        if presets is None:
            raise ConfigError("the Lab's configuration was not given to this process")

        async def step() -> int:
            async with self.deps.db.session() as session:
                return await amend_queued(
                    self.deps.generations(session),
                    [UUID(g) for g in generation_ids],
                    instruction,
                    phrase=presets.amendment,
                )

        return await guarded(step)
