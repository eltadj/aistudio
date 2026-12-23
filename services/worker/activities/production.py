"""Activities of an episode: thin wrappers over `studio_core.production` (docs/plan.md 12)."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast
from uuid import UUID

from temporalio import activity

from services.worker.activities.lab import guarded
from studio_core.deps import StudioDeps
from studio_core.errors import StudioError
from studio_core.lab.orchestration import (
    EPISODE_FAILED,
    EPISODE_MAKE,
    EPISODE_NEXT,
    EPISODE_STOP,
    EPISODE_THINK,
    UNIT_NEXT,
    UNIT_PERCEIVE,
    UNIT_REPAIR,
    EpisodePlan,
    GenerationFailure,
    UnitStep,
)
from studio_core.lab.runner import GenerationRunner
from studio_core.production.build import EpisodeBuild
from studio_core.production.state import Step


class ProductionActivities:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps
        self.build = EpisodeBuild(deps)

    def all(self) -> list[Callable[..., object]]:
        return [
            self.unit_next,
            self.unit_perceive,
            self.unit_repair,
            self.episode_next,
            self.episode_think,
            self.episode_make,
            self.episode_stop,
            self.episode_failed,
        ]

    @activity.defn(name=EPISODE_NEXT)
    async def episode_next(self, episode_id: str, running: list[str]) -> EpisodePlan:
        return await guarded(lambda: self.build.next(UUID(episode_id), running))

    @activity.defn(name=EPISODE_THINK)
    async def episode_think(self, episode_id: str, step: str) -> None:
        await guarded(lambda: self.build.think(UUID(episode_id), cast(Step, step)))

    @activity.defn(name=EPISODE_MAKE)
    async def episode_make(self, episode_id: str, step: str) -> None:
        await guarded(lambda: self.build.make(UUID(episode_id), cast(Step, step)))

    @activity.defn(name=EPISODE_STOP)
    async def episode_stop(self, episode_id: str) -> None:
        await guarded(lambda: self.build.stop(UUID(episode_id)))

    @activity.defn(name=EPISODE_FAILED)
    async def episode_failed(self, episode_id: str, step: str, failure: GenerationFailure) -> None:
        broken = StudioError(failure.message)
        await guarded(lambda: self.build.failed(UUID(episode_id), cast(Step, step), broken))

    @activity.defn(name=UNIT_NEXT)
    async def unit_next(self, unit_id: str, cancel: bool) -> UnitStep:
        async def step() -> UnitStep:
            if cancel:  # what was never asked for is given up, its reservation released
                async with self.deps.db.session() as s:
                    waiting = await self.deps.takes(s).waiting([UUID(unit_id)])
                for generation_id in waiting:
                    await GenerationRunner(self.deps).finish(generation_id, "cancelled")
            async with self.deps.db.session() as s:
                return await self.deps.takes(s).step(UUID(unit_id), cancel=cancel)

        return await guarded(step)

    @activity.defn(name=UNIT_PERCEIVE)
    async def unit_perceive(self, take_id: str) -> str:
        return await guarded(lambda: self.deps.perception().take(UUID(take_id)))

    @activity.defn(name=UNIT_REPAIR)
    async def unit_repair(self, take_id: str) -> str:
        return await guarded(lambda: self.deps.repairs().decide(UUID(take_id)))
