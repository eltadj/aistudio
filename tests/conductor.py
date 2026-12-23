"""Plays an episode as `EpisodeBuildWorkflow` would, without Temporal: one thing at a time."""

from __future__ import annotations

import asyncio
from uuid import UUID

from studio_core.deps import StudioDeps
from studio_core.errors import StudioError
from studio_core.lab.orchestration import GenerationFailure
from studio_core.lab.runner import GenerationRunner
from studio_core.production.build import EpisodeBuild


async def make_generation(deps: StudioDeps, generation_id: UUID) -> None:
    runner = GenerationRunner(deps)
    try:
        plan = await runner.prepare(generation_id)
        if plan.asynchronous:
            await runner.submit(generation_id)
            while not await runner.poll(generation_id):  # noqa: ASYNC110 (a fake provider)
                await asyncio.sleep(0.02)
            await runner.collect(generation_id)
        else:
            await runner.run(generation_id)
        await runner.settle(generation_id)
    except StudioError as exc:
        failure = GenerationFailure(exc.code, str(exc.detail), retryable=bool(exc.retryable))
        await runner.finish(generation_id, "failed", failure)


async def make_clip(deps: StudioDeps, unit_id: UUID) -> None:
    while True:
        async with deps.db.session() as s:
            step = await deps.takes(s).step(unit_id)
        if step.do == "generate":
            assert step.generation_id is not None
            await make_generation(deps, UUID(step.generation_id))
        elif step.do == "perceive":
            assert step.take_id is not None
            await deps.perception().take(UUID(step.take_id))
        elif step.do == "repair":
            assert step.take_id is not None
            await deps.repairs().decide(UUID(step.take_id))
        else:
            return


async def conduct(deps: StudioDeps, episode_id: UUID, *, most: int = 60) -> str:
    """Until nothing is left to do without a person. The stage it stops at."""
    build = EpisodeBuild(deps)
    for _ in range(most):
        plan = await build.next(episode_id)
        if not plan.jobs:
            return plan.status
        for job in plan.jobs:
            match job.kind:
                case "generation":
                    await make_generation(deps, UUID(job.target))
                case "clip":
                    await make_clip(deps, UUID(job.target))
                case "think":
                    await build.think(episode_id, job.target)  # type: ignore[arg-type]
                case "make":
                    await build.make(episode_id, job.target)  # type: ignore[arg-type]
    raise AssertionError(f"still something to do after {most} turns: {plan.jobs}")
