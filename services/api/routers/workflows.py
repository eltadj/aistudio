"""Interrupting what runs (docs/plan.md 12 and 16; ticket L2-09).

`POST /workflows/{id}/signal` pauses, resumes, cancels or amends the workflow of a job, and
changes the mode of an Autopilot run. A paused workflow starts nothing new; an instruction goes
to what is not yet submitted; a job already submitted is paid for and finishes. The id is the
`workflow_id` of a job card (`GET /jobs`) or of a run.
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
from services.api.routers.autopilot import AutopilotDep
from services.api.schemas import WorkflowOut, WorkflowSignalIn
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.lab.explorations import ExplorationService
from studio_core.lab.orchestration import (
    AMEND_SIGNAL,
    CANCEL_SIGNAL,
    PAUSE_SIGNAL,
    RESUME_SIGNAL,
    SET_MODE_SIGNAL,
    WORKFLOW_SIGNALS,
    workflow_parts,
)
from studio_core.logging import get_logger

router = APIRouter(tags=["workflows"], dependencies=[Depends(require_user)])
log = get_logger("api.workflows")
AUTOPILOT, SHEET, GENERATION = "lab-autopilot-", "character-sheet-", "lab-generation-"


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
    _, _, signals = await _parts(session, workflow_id)
    state = await launcher.state(workflow_id)
    return WorkflowOut(
        id=workflow_id,
        running=state.running,
        paused=state.paused,
        signals=signals if state.running else [],
    )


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
