"""Activities of the distribution: thin wrappers over `studio_core.distribution` (ADR 0025)."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from temporalio import activity

from services.worker.activities.lab import guarded
from studio_core.deps import StudioDeps
from studio_core.lab.orchestration import (
    DISTRIBUTION_WIDEN,
    PUBLISH_LOOK,
    PUBLISH_NEXT,
    PUBLISH_SEND,
    PUBLISH_STOP,
    PublishStep,
)


class DistributionActivities:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    def all(self) -> list[Callable[..., object]]:
        return [self.widen, self.next, self.send, self.look, self.stop]

    @activity.defn(name=DISTRIBUTION_WIDEN)
    async def widen(self, episode_id: str) -> str:
        made = await guarded(lambda: self.deps.episode_files().make_wide(UUID(episode_id)))
        return str(made)

    @activity.defn(name=PUBLISH_NEXT)
    async def next(self, publication_id: str) -> PublishStep:
        return await guarded(lambda: self.deps.sending().next(UUID(publication_id)))

    @activity.defn(name=PUBLISH_SEND)
    async def send(self, publication_id: str) -> None:
        await guarded(lambda: self.deps.sending().send(UUID(publication_id)))

    @activity.defn(name=PUBLISH_LOOK)
    async def look(self, publication_id: str) -> None:
        await guarded(lambda: self.deps.sending().look(UUID(publication_id)))

    @activity.defn(name=PUBLISH_STOP)
    async def stop(self, publication_id: str, code: str) -> None:
        await guarded(lambda: self.deps.sending().stop(UUID(publication_id), code))
