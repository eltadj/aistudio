"""Character sheets (docs/plan.md 17.7 step 7, sections 12 and 16; ticket L1-07).

`POST /explorations/{id}/character-sheet/estimate` prices each set; the launch writes one
generation per set and starts CharacterSheetWorkflow, which runs them one after the other.
A sheet is paused, resumed or cancelled as a whole; each generation can still be cancelled.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select

from services.api.deps import (
    BudgetGuardDep,
    GenerationRunnerDep,
    GenerationServiceDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    UserDep,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.schemas import (
    CapUsageOut,
    GenerationOut,
    SheetCellOut,
    SheetEstimateIn,
    SheetEstimateOut,
    SheetIn,
    SheetOut,
    SheetSetOut,
    SheetSignalOut,
)
from studio_core.config import LabPresetsConfig
from studio_core.db import models
from studio_core.errors import BudgetExceeded, InvalidInput, NotFound, OrchestratorUnavailable
from studio_core.lab.explorations import ExplorationService
from studio_core.lab.orchestration import GenerationFailure
from studio_core.lab.sheets import (
    CharacterSheetService,
    PlannedSet,
    SheetSet,
    SheetSetRequest,
    expand_set,
    sheet_sets,
    total_usd,
)
from studio_core.logging import get_logger
from studio_core.providers.budget import BudgetGuard, Estimate

router = APIRouter(tags=["sheets"], dependencies=[Depends(require_user)])
log = get_logger("api.sheets")
PROBLEMS: dict[int | str, dict[str, Any]] = {
    409: {"description": "confirmation_required, budget_exceeded or no concept yet"}
}


def _presets(request: Request) -> LabPresetsConfig:
    presets: LabPresetsConfig = request.app.state.lab_presets
    return presets


def _set_out(sheet_set: SheetSet, usd: Decimal | None, free: str | None) -> SheetSetOut:
    return SheetSetOut(
        set=sheet_set.key,
        label=sheet_set.label,
        cells=[SheetCellOut(key=c.key, label=c.label, attrs=c.attrs) for c in sheet_set.cells],
        free=free,
        estimated_usd=None if usd is None else float(usd),
    )


async def _estimate(
    guard: BudgetGuard, planned: list[PlannedSet], confirm_above: Decimal
) -> Estimate:
    usd = total_usd(planned)
    return await guard.estimate_usd(usd, confirm_above_usd=confirm_above, scope="lab")


@router.post(
    "/explorations/{exploration_id}/character-sheet/estimate",
    response_model=SheetEstimateOut,
    responses=PROBLEMS,
)
async def estimate_sheet(
    exploration_id: UUID,
    body: SheetEstimateIn,
    request: Request,
    session: SessionDep,
    service: GenerationServiceDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> SheetEstimateOut:
    """The sets of the entity's kind, the cost of each set asked and their total (nothing is
    written). Without `sets`, every set is priced."""
    presets = _presets(request)
    exploration = await ExplorationService(session, ui).get(exploration_id)
    sheets = CharacterSheetService(session, service, presets)
    kind_sets = sheet_sets(presets, exploration.kind)
    asked = body.sets or [SheetSetRequest(set=key) for key in kind_sets]
    planned = await sheets.plan(exploration, asked, body.backend_id)
    estimate = await _estimate(guard, planned, ui.confirm_above_usd)
    context = await sheets.context(exploration)
    blocking = estimate.blocking
    return SheetEstimateOut(
        concept_asset_id=context.concept.id,
        available=[
            _set_out(
                expand_set(presets, exploration.kind, SheetSetRequest(set=key)), None, preset.free
            )
            for key, preset in kind_sets.items()
        ],
        sets=[
            _set_out(p.sheet_set, p.priced.usd, kind_sets[p.sheet_set.key].free) for p in planned
        ],
        estimated_usd=float(estimate.usd),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if blocking is None else blocking.scope,
        requires_confirmation=estimate.requires_confirmation,
        confirm_above_usd=float(estimate.confirm_above_usd),
    )


@router.post(
    "/explorations/{exploration_id}/character-sheet",
    status_code=202,
    response_model=SheetOut,
    responses=PROBLEMS,
)
async def launch_sheet(
    exploration_id: UUID,
    body: SheetIn,
    request: Request,
    session: SessionDep,
    service: GenerationServiceDep,
    runner: GenerationRunnerDep,
    guard: BudgetGuardDep,
    launcher: LauncherDep,
    user: UserDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Launch a sheet from the chosen concept (Idempotency-Key required): one generation per
    set, run one after the other by CharacterSheetWorkflow. Above `confirm_above_usd`, the
    body confirms at least the total (409 `confirmation_required`)."""
    if idem.key is None:
        raise InvalidInput("a launch needs an Idempotency-Key header", field="Idempotency-Key")
    if (replay := await idem.replay(session)) is not None:
        return replay
    explorations = ExplorationService(session, ui)
    exploration = await explorations.get(exploration_id, lock=True)
    sheets = CharacterSheetService(session, service, _presets(request))
    planned = await sheets.plan(exploration, body.sets, body.backend_id)
    estimate = await _estimate(guard, planned, ui.confirm_above_usd)
    estimate.check_confirmation(body.confirm_usd)
    if (cap := estimate.blocking) is not None:
        raise BudgetExceeded(
            f"{cap.scope} cap: {estimate.usd} $ asked, {cap.remaining_usd} $ left",
            scope=cap.scope,
            requested_usd=str(estimate.usd),
            remaining_usd=str(cap.remaining_usd),
        )
    sheet_id, generations = await sheets.create(exploration, planned, created_by=user)
    await explorations.touch(exploration)
    out = SheetOut(sheet_id=sheet_id, generations=[GenerationOut.of(g, []) for g in generations])
    response = await idem.respond(session, 202, out)
    await session.commit()  # the workflow reads the rows: they must exist before the start
    try:
        await launcher.start_sheet(sheet_id, [g.id for g in generations])
    except OrchestratorUnavailable as exc:
        await session.execute(
            delete(models.IdempotencyKey).where(
                models.IdempotencyKey.principal == idem.principal,
                models.IdempotencyKey.key == idem.key,
            )
        )
        await session.commit()
        for generation in generations:
            await runner.finish(
                generation.id,
                "failed",
                GenerationFailure(code=exc.code, message=exc.detail, retryable=True),
            )
        log.warning("lab.sheet_launch_failed", sheet_id=str(sheet_id), detail=exc.detail)
        raise
    log.info("lab.sheet_launched", sheet_id=str(sheet_id), sets=len(generations))
    return response


@router.post(
    "/character-sheets/{sheet_id}/{signal}", status_code=202, response_model=SheetSignalOut
)
async def signal_sheet(
    sheet_id: UUID,
    signal: Literal["pause", "resume", "cancel"],
    session: SessionDep,
    launcher: LauncherDep,
) -> SheetSignalOut:
    """Pause (no new set starts), resume, or cancel the sets not yet submitted. A set
    already submitted is paid for and finishes."""
    g = models.Generation
    found = await session.scalar(
        select(g.id).where(g.sheet["sheet_id"].astext == str(sheet_id)).limit(1)
    )
    if found is None:
        raise NotFound(f"character sheet {sheet_id} not found")
    running = await launcher.signal_sheet(sheet_id, signal)
    log.info("lab.sheet_signalled", sheet_id=str(sheet_id), signal=signal, running=running)
    return SheetSignalOut(sheet_id=sheet_id, signal=signal, running=running)
