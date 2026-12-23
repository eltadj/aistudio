"""Activities of an episode: thin wrappers over `studio_core.production` (docs/plan.md 12)."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from temporalio import activity

from services.worker.activities.lab import guarded
from studio_core.deps import StudioDeps
from studio_core.lab.orchestration import UNIT_NEXT, UNIT_PERCEIVE, UnitStep
from studio_core.lab.runner import GenerationRunner


class ProductionActivities:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    def all(self) -> list[Callable[..., object]]:
        return [self.unit_next, self.unit_perceive]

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
        async def perceive() -> str:
            async with self.deps.db.session() as s:
                return await self.deps.takes(s).perceive(UUID(take_id))

        return await guarded(perceive)
