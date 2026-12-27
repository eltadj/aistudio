"""Activities of the distribution: thin wrappers over `studio_core.distribution` (ADR 0025)."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from temporalio import activity

from services.worker.activities.lab import guarded
from studio_core.deps import StudioDeps
from studio_core.lab.orchestration import DISTRIBUTION_WIDEN


class DistributionActivities:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    def all(self) -> list[Callable[..., object]]:
        return [self.widen]

    @activity.defn(name=DISTRIBUTION_WIDEN)
    async def widen(self, episode_id: str) -> str:
        made = await guarded(lambda: self.deps.episode_files().make_wide(UUID(episode_id)))
        return str(made)
