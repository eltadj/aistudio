"""Interrupting what runs (docs/plan.md 12 and 16; ticket L2-09).

`POST /workflows/{id}/signal` pauses, resumes, cancels or amends the workflow of a job, and
changes the mode of an Autopilot run. A paused workflow starts nothing new; an instruction goes
to what is not yet submitted; a job already submitted is paid for and finishes. The id is the
`workflow_id` of a job card (`GET /jobs`), of a run or of an episode, which also takes
`replace_reference` and `regenerate` (M5-03): the change is written, then the workflow woken.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from services.api.deps import (
    GenerationRunnerDep,
    HumanDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    require_user,
)
from services.api.launching import check_launch
from services.api.routers.autopilot import AutopilotDep
from services.api.schemas import WorkflowOut, WorkflowSignalIn
from services.api.studio import StudioDep, wake
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.lab.explorations import ExplorationService
from studio_core.lab.orchestration import (
    AMEND_SIGNAL,
    CANCEL_SIGNAL,
    PAUSE_SIGNAL,
    REGENERATE_SIGNAL,
    REPLACE_REFERENCE_SIGNAL,
    RESUME_SIGNAL,
    SET_MODE_SIGNAL,
    WORKFLOW_SIGNALS,
    episode_build_workflow_id,
    workflow_parts,
)
from studio_core.logging import get_logger
from studio_core.production.build import EpisodeBuild
from studio_core.production.episodes import EpisodeService
from studio_core.production.state import CLOSED, BuildState
from studio_core.production.steps import StepService

router = APIRouter(tags=["workflows"], dependencies=[Depends(require_user)])
log = get_logger("api.workflows")
AUTOPILOT, SHEET, GENERATION = "lab-autopilot-", "character-sheet-", "lab-generation-"
EPISODE = "episode-"


async def _generations(
    session: SessionDep, prefix: str, object_id: UUID
) -> list[models.Generation]:
    """The generations of a sheet or of a single launch, in their order."""
    g = models.Generation
    stmt = select(g).order_by(g.created_at, g.id)
    stmt = (
        stmt.where(g.id == object_id)
        if prefix == GENERATION
        else stmt.where(g.sheet["sheet_id"].astext == str(object_id))
    )
    return list(await session.scalars(stmt))


async def _parts(session: SessionDep, workflow_id: str) -> tuple[str, UUID, list[str]]:
    """The kind of a workflow, its object, and the signals it answers to."""
    parts = workflow_parts(workflow_id)
    if parts is None:
        raise NotFound(f"workflow {workflow_id!r} not found")
    prefix, object_id = parts
    signals = list(WORKFLOW_SIGNALS[prefix])
    if prefix == AUTOPILOT:
        known = await session.get(models.AutopilotRun, object_id) is not None
    elif prefix == EPISODE:
        known = await session.get(models.Episode, object_id) is not None
    else:
        generations = await _generations(session, prefix, object_id)
        known = bool(generations)
        # The words of a spoken line are what is said: an instruction would be read aloud.
        if AMEND_SIGNAL in signals and all(g.media == "audio" for g in generations):
            signals.remove(AMEND_SIGNAL)
    if not known:
        raise NotFound(f"workflow {workflow_id!r} not found")
    return prefix, object_id, signals


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
async def get_workflow(workflow_id: str, session: SessionDep, launcher: LauncherDep) -> WorkflowOut:
    """Whether a workflow runs, whether it is paused, and the signals it answers to."""
    prefix, object_id, signals = await _parts(session, workflow_id)
    state = await launcher.state(workflow_id)
    if prefix == EPISODE:  # it takes decisions whether it runs or not
        return await _episode_state(session, object_id, workflow_id, state.running, signals)
    return WorkflowOut(
        id=workflow_id,
        running=state.running,
        paused=state.paused,
        signals=signals if state.running else [],
    )


async def _episode_state(
    session: SessionDep, episode_id: UUID, workflow_id: str, running: bool, signals: list[str]
) -> WorkflowOut:
    episode = await session.get_one(models.Episode, episode_id, populate_existing=True)
    closed = episode.status in CLOSED
    return WorkflowOut(
        id=workflow_id,
        running=running,
        paused=BuildState.read(episode).paused,
        signals=[] if closed else signals,
    )


async def _signal_episode(
    session: SessionDep,
    launcher: LauncherDep,
    deps: StudioDeps,
    ui: UiConfigDep,
    episode_id: UUID,
    body: WorkflowSignalIn,
    *,
    by: str,
) -> None:
    episodes = EpisodeService(session, deps)
    if body.signal == CANCEL_SIGNAL:
        if not await launcher.signal(episode_build_workflow_id(episode_id), CANCEL_SIGNAL):
            await session.commit()
            await EpisodeBuild(deps).stop(episode_id)
        return
    if body.signal in (PAUSE_SIGNAL, RESUME_SIGNAL):
        await episodes.pause(episode_id, body.signal == PAUSE_SIGNAL)
    elif body.signal == SET_MODE_SIGNAL and body.mode is not None:
        await episodes.set_mode(episode_id, body.mode)
    elif body.signal == AMEND_SIGNAL:
        await episodes.amend(episode_id, " ".join((body.instruction or "").split()))
    elif body.signal == REPLACE_REFERENCE_SIGNAL:
        compiler = deps.compiler(session)
        if body.unit_id is None:
            raise InvalidInput("say which clip changes", field="unit_id")
        if (await compiler.unit(body.unit_id)).episode_id != episode_id:
            raise NotFound(f"generation unit {body.unit_id} is not in this episode")
        await compiler.set_overrides(body.unit_id, body.overrides)
    elif body.signal == REGENERATE_SIGNAL:
        if not body.shots:
            raise InvalidInput("say which shots are redone", field="shots")
        steps = StepService(session, deps)
        plan = await steps.plan(
            episode_id, "clips", note=(body.instruction or "").strip(), shots=body.shots
        )
        estimate = await deps.guard.estimate_usd(
            plan.usd,
            confirm_above_usd=ui.confirm_above_usd,
            scope="episode",
            episode_id=episode_id,
        )
        check_launch(estimate, body.confirm_usd)
        await steps.start(episode_id, plan, by=by)
    await wake(session, launcher, deps, episode_id)


@router.post("/workflows/{workflow_id}/signal", status_code=202, response_model=WorkflowOut)
async def signal_workflow(
    workflow_id: str,
    body: WorkflowSignalIn,
    request: Request,
    session: SessionDep,
    launcher: LauncherDep,
    runner: GenerationRunnerDep,
    autopilot: AutopilotDep,
    ui: UiConfigDep,
    deps: StudioDep,
    user: HumanDep,
) -> WorkflowOut:
    """409 when it no longer runs (nothing left to pause or amend); cancelling something that
    has no workflow any more ends it here."""
    prefix, object_id, signals = await _parts(session, workflow_id)
    signal = body.signal
    if signal not in signals:
        raise InvalidInput(f"{workflow_id} does not answer to {signal!r}", field="signal")
    args: tuple[str, ...] = ()
    if signal == AMEND_SIGNAL:
        words = " ".join((body.instruction or "").split())
        if not words:
            raise InvalidInput("say what to change", field="instruction")
        args = (words,)
    if signal == SET_MODE_SIGNAL:
        if body.mode is None:
            raise InvalidInput("say which mode takes over", field="mode")
        args = (body.mode,)

    if prefix == EPISODE:
        await _signal_episode(session, launcher, deps, ui, object_id, body, by=user)
        state = await launcher.state(workflow_id)
        return await _episode_state(session, object_id, workflow_id, state.running, signals)
    if prefix == AUTOPILOT:
        run = await autopilot.get(object_id)
        if signal in (PAUSE_SIGNAL, RESUME_SIGNAL):
            await autopilot.pause(run.id, signal == PAUSE_SIGNAL)
        elif signal == AMEND_SIGNAL:
            await autopilot.amend(run.id, args[0])
        elif signal == CANCEL_SIGNAL or body.mode not in (None, "autopilot"):
            await autopilot.close(run.id)
            if body.mode is not None:
                await ExplorationService(session, ui).update(run.exploration_id, mode=body.mode)
        await session.commit()
    running = await launcher.signal(workflow_id, signal, *args)
    log.info("workflow.signalled", workflow_id=workflow_id, signal=signal, running=running, by=user)
    if not running and signal == CANCEL_SIGNAL and prefix != AUTOPILOT:
        waiting = [
            g.id for g in await _generations(session, prefix, object_id) if g.status == "queued"
        ]
        await session.commit()
        for generation_id in waiting:
            await runner.finish(generation_id, "cancelled")
    elif not running and signal in (PAUSE_SIGNAL, RESUME_SIGNAL, AMEND_SIGNAL):
        raise InvalidStateTransition(f"{workflow_id} no longer runs")
    paused = signal == PAUSE_SIGNAL
    if running and signal not in (PAUSE_SIGNAL, RESUME_SIGNAL):
        paused = (await launcher.state(workflow_id)).paused
    return WorkflowOut(
        id=workflow_id,
        running=running,
        paused=paused,
        signals=signals if running else [],
    )
