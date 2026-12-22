"""The Autopilot of the guided journeys (docs/plan.md 12, 17.7 and 17.10; ticket L2-09).

`POST /explorations/{id}/autopilot/estimate` prices each step for the envelope box; the same
path without `/estimate` starts a run inside the envelope a person gives. The run stops by
itself, with a reason: `POST /autopilot-runs/{id}/continue` goes on after the person's decision,
with a larger envelope when it was used up. Pause, resume, instruction, cancel and « reprendre la
main » are signals of its workflow (`routers/workflows.py`). People only: an agent never starts
nor continues a run.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_UP, Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from services.api.deps import (
    AssetServiceDep,
    BudgetGuardDep,
    GenerationServiceDep,
    HumanDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.routers.assist import AssistServiceDep
from services.api.schemas import (
    AutopilotContinueIn,
    AutopilotEstimateOut,
    AutopilotRunOut,
    AutopilotRunsOut,
    AutopilotStatus,
    PlannedStepOut,
)
from studio_core.db import models
from studio_core.errors import OrchestratorUnavailable
from studio_core.lab.autopilot import AutopilotService
from studio_core.lab.explorations import Envelope, ExplorationService
from studio_core.logging import get_logger

router = APIRouter(tags=["autopilot"], dependencies=[Depends(require_user)])
log = get_logger("api.autopilot")
STEP_USD = Decimal("0.5")  # a suggested budget is a round number of half dollars


def get_autopilot(
    request: Request,
    session: SessionDep,
    generations: GenerationServiceDep,
    assets: AssetServiceDep,
    assist: AssistServiceDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> AutopilotService:
    state = request.app.state
    return AutopilotService(
        session,
        generations=generations,
        assets=assets,
        assist=assist,
        budget=guard,
        presets=state.lab_presets,
        ui=ui,
        capsules=state.capsules_config,
        embedder=state.embedder,
    )


AutopilotDep = Annotated[AutopilotService, Depends(get_autopilot)]


async def run_out(service: AutopilotService, run: models.AutopilotRun) -> AutopilotRunOut:
    return AutopilotRunOut.of(await service.view(run))


@router.post(
    "/explorations/{exploration_id}/autopilot/estimate", response_model=AutopilotEstimateOut
)
async def estimate_autopilot(
    exploration_id: UUID, session: SessionDep, service: AutopilotDep, ui: UiConfigDep
) -> AutopilotEstimateOut:
    """What each step would make and cost, and the envelope proposed. Nothing is written."""
    exploration = await ExplorationService(session, ui).get(exploration_id)
    steps = await service.estimate(exploration)
    config = ui.autopilot
    total = sum((s.usd for s in steps), Decimal(0))
    # Room for the stop at `stop_at` and for one image made again.
    wanted = (total / Decimal(str(config.stop_at)) * Decimal("1.1") / STEP_USD).to_integral_value(
        ROUND_UP
    ) * STEP_USD
    return AutopilotEstimateOut(
        steps=[PlannedStepOut.of(s) for s in steps],
        usd=float(total),
        suggested_budget_usd=float(max(config.budget_usd, wanted)),
        max_steps=max(config.max_steps, sum(s.actions for s in steps)),
        stop_at=config.stop_at,
    )


async def _launch(
    run: models.AutopilotRun, session: SessionDep, launcher: LauncherDep, service: AutopilotService
) -> None:
    """Commits, then starts the workflow; a run that cannot start is closed, its reason said."""
    await session.commit()  # the workflow reads the row: it must exist before the start
    try:
        await launcher.start_autopilot(run.id)
    except OrchestratorUnavailable:
        await service.close(run.id)
        await session.commit()
        raise


@router.post(
    "/explorations/{exploration_id}/autopilot",
    status_code=202,
    response_model=AutopilotRunOut,
    responses={409: {"description": "already conducted, or its journey is over"}},
)
async def start_autopilot(
    exploration_id: UUID,
    body: Envelope,
    session: SessionDep,
    service: AutopilotDep,
    launcher: LauncherDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """« Démarrer »: the journey is conducted inside this envelope. It never validates a
    reference, chooses an official one nor enters the canon."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await service.start(exploration_id, body, created_by=user)
    await _launch(run, session, launcher, service)
    return await idem.respond(session, 202, await run_out(service, run))


@router.get("/explorations/{exploration_id}/autopilot", response_model=AutopilotRunOut | None)
async def current_autopilot(
    exploration_id: UUID, session: SessionDep, service: AutopilotDep, ui: UiConfigDep
) -> AutopilotRunOut | None:
    """The latest run of an exploration, whatever its state; null when there was none."""
    await ExplorationService(session, ui).get(exploration_id)
    run = await service.latest(exploration_id)
    return None if run is None else await run_out(service, run)


@router.get("/autopilot-runs", response_model=AutopilotRunsOut)
async def list_runs(
    service: AutopilotDep,
    universe_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[list[AutopilotStatus] | None, Query()] = None,
) -> AutopilotRunsOut:
    """Runs by state, latest first. By default the open ones: running, paused or stopped."""
    wanted: Sequence[str] = status or models.AUTOPILOT_OPEN
    runs = await service.listing(universe_id=universe_id, statuses=wanted)
    return AutopilotRunsOut(items=[await run_out(service, r) for r in runs])


@router.get("/autopilot-runs/{run_id}", response_model=AutopilotRunOut)
async def get_run(run_id: UUID, service: AutopilotDep) -> AutopilotRunOut:
    return await run_out(service, await service.get(run_id))


@router.post("/autopilot-runs/{run_id}/continue", status_code=202, response_model=AutopilotRunOut)
async def continue_run(
    run_id: UUID,
    body: AutopilotContinueIn,
    session: SessionDep,
    service: AutopilotDep,
    launcher: LauncherDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Goes on after a stop, with the person's decision: a larger envelope, another
    instruction, or simply their agreement to an image the checks doubt."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await service.resume(
        run_id,
        budget_usd=body.budget_usd,
        max_steps=body.max_steps,
        instruction=body.instruction,
    )
    log.info("autopilot.continued", run_id=str(run.id), by=user)
    await _launch(run, session, launcher, service)
    return await idem.respond(session, 202, await run_out(service, run))
