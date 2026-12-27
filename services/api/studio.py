"""The services of an episode, as the worker builds them (`StudioDeps`), and how a decision
written by a route reaches `EpisodeBuildWorkflow` (ADR 0014)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import BackendsDep, BudgetGuardDep, DatabaseDep, SettingsDep
from services.api.idempotency import Idempotency
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import OrchestratorUnavailable
from studio_core.lab.launcher import GenerationLauncher
from studio_core.logging import get_logger
from studio_core.media import MediaTools
from studio_core.production.build import EpisodeBuild

log = get_logger("api.studio")


def get_studio(
    request: Request,
    db: DatabaseDep,
    settings: SettingsDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
) -> StudioDeps:
    state = request.app.state
    return StudioDeps(
        db=db,
        store=state.store,
        assets_config=state.assets_config,
        guard=guard,
        backends=backends,
        presign_ttl_s=settings.s3_presign_ttl_s,
        media=MediaTools(state.assets_config.media),
        sheet_checks=state.lab_presets.sheet_checks,
        in_set_sheets=state.lab_presets.references.in_set_sheets,
        llm=state.assist_llm,
        llm_config=state.llm_config,
        agent_models=settings.agent_models,
        prompts=state.prompts,
        presets=state.lab_presets,
        ui=state.ui_config,
        capsules=state.capsules_config,
        embedder=state.embedder,
        production=state.production_config,
        lint=state.lint_config,
        voices=state.voices_config,
        qc=state.qc_config,
        learning=state.learning_config,
        canaries=state.canaries,
        transcriber=state.transcriber,
        tracker=state.tracker,
        publishers=state.publishers,
        agent_max_turns=settings.agent_max_turns,
    )


StudioDep = Annotated[StudioDeps, Depends(get_studio)]


async def wake(
    session: AsyncSession,
    launcher: GenerationLauncher,
    deps: StudioDeps,
    episode_id: UUID,
    *,
    idem: Idempotency | None = None,
) -> None:
    """Commits the decision, then has the workflow of the episode read it. If that cannot be
    done, nothing stays half launched, and the same action can be asked again."""
    await session.commit()
    try:
        await launcher.wake_episode(episode_id)
    except OrchestratorUnavailable as exc:
        if idem is not None and idem.key is not None:
            await session.execute(
                delete(models.IdempotencyKey).where(
                    models.IdempotencyKey.principal == idem.principal,
                    models.IdempotencyKey.key == idem.key,
                )
            )
            await session.commit()
        await EpisodeBuild(deps).stop(episode_id, keep_mode=True)
        log.warning("episode.wake_failed", episode_id=str(episode_id), detail=exc.detail)
        raise


async def nudge(
    session: AsyncSession, launcher: GenerationLauncher, episode: models.Episode
) -> None:
    """The same after a change that launches nothing: the Autopilot may have something to do,
    and a stopped service is no reason to refuse the change."""
    await session.commit()
    if episode.status not in ("blocking", "animatic_review", "generating", "final_review"):
        return
    try:
        await launcher.wake_episode(episode.id)
    except OrchestratorUnavailable as exc:
        log.warning("episode.nudge_failed", episode_id=str(episode.id), detail=exc.detail)
