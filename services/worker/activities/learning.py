"""What the studio does each night: thin wrappers over `studio_core.learning` (ADR 0019)."""

from __future__ import annotations

from collections.abc import Callable

from temporalio import activity

from services.worker.activities.lab import guarded
from studio_core.deps import StudioDeps
from studio_core.lab.orchestration import LEARN
from studio_core.learning.heads import FaceLearning


class LearningActivities:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    def all(self) -> list[Callable[..., object]]:
        return [self.learn]

    @activity.defn(name=LEARN)
    async def learn(self) -> None:
        async def night() -> None:
            async with self.deps.db.session() as s:
                await self.deps.learn(s).calibrate()
            await FaceLearning(self.deps).learn()

        await guarded(night)
