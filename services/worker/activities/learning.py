"""What the studio does each night: thin wrappers over `studio_core.learning` (ADR 0019)."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from temporalio import activity

from services.worker.activities.lab import guarded
from studio_core.deps import StudioDeps
from studio_core.lab.orchestration import LEARN, TRIAL_JUDGE, TRIALS_OPEN, TrialClip
from studio_core.learning.heads import FaceLearning


class LearningActivities:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    def all(self) -> list[Callable[..., object]]:
        return [self.learn, self.trials_open, self.trial_judge]

    @activity.defn(name=LEARN)
    async def learn(self) -> None:
        async def night() -> None:
            async with self.deps.db.session() as s:
                await self.deps.learn(s).calibrate()
            await FaceLearning(self.deps).learn()
            async with self.deps.db.session() as s:
                await self.deps.trials().score(s)

        await guarded(night)

    @activity.defn(name=TRIALS_OPEN)
    async def trials_open(self) -> list[TrialClip]:
        opened = await guarded(self.deps.trials().night)
        return [TrialClip(str(o.trial_id), str(o.generation_id)) for o in opened]

    @activity.defn(name=TRIAL_JUDGE)
    async def trial_judge(self, trial_id: str) -> str:
        return await guarded(lambda: self.deps.trials().judge(UUID(trial_id)))
