"""The voice studio (docs/plan.md, screen S10; ticket L2-07, ADR 0010).

`GET /voices` lists the ready voices, `GET /universes/{id}/voices` the characters who have one.
`POST /explorations/{id}/lines` has voices speak: the same line by several of them, to compare,
or a dialogue. One generation per line, priced first, run one after the other like a sheet.
Giving a voice to a character is `POST /explorations/{id}/voice`, a person's decision.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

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
from services.api.launching import check_launch, start_together
from services.api.schemas import (
    AssetOut,
    CapUsageOut,
    GenerationOut,
    LinesEstimateIn,
    LinesEstimateOut,
    LinesIn,
    LinesOut,
    ReadyVoiceOut,
    UniverseVoiceOut,
)
from studio_core.errors import InvalidInput
from studio_core.lab.explorations import ExplorationService
from studio_core.lab.voices import Line, VoiceStudio, lines_usd
from studio_core.logging import get_logger

router = APIRouter(tags=["voices"], dependencies=[Depends(require_user)])
log = get_logger("api.voices")
PROBLEMS: dict[int | str, dict[str, object]] = {
    409: {"description": "confirmation_required or budget_exceeded"}
}


def get_voice_studio(
    request: Request, session: SessionDep, generations: GenerationServiceDep
) -> VoiceStudio:
    return VoiceStudio(session, generations, request.app.state.voices_config)


VoiceStudioDep = Annotated[VoiceStudio, Depends(get_voice_studio)]


@router.get("/voices", response_model=list[ReadyVoiceOut])
async def list_voices(studio: VoiceStudioDep) -> list[ReadyVoiceOut]:
    """The ready voices of the models configured here (none without a voice service)."""
    return [ReadyVoiceOut.of(v) for v in studio.library()]


@router.get("/universes/{universe_id}/voices", response_model=list[UniverseVoiceOut])
async def list_universe_voices(universe_id: UUID, studio: VoiceStudioDep) -> list[UniverseVoiceOut]:
    """The characters who have a voice, with the sound that is theirs."""
    return [
        UniverseVoiceOut(
            entity_id=v.entity.id,
            name=v.entity.name,
            slug=v.entity.slug,
            thumbnail_asset_id=v.entity.thumbnail_asset_id,
            asset=AssetOut.of(v.asset),
            speaks=v.speaks,
        )
        for v in await studio.of_universe(universe_id)
    ]


def _lines(body: LinesEstimateIn) -> list[Line]:
    return [
        Line(
            voice=line.voice,
            text=line.text,
            speaker=line.speaker.strip(),
            index=n if line.index is None else line.index,
        )
        for n, line in enumerate(body.lines)
    ]


@router.post(
    "/explorations/{exploration_id}/lines/estimate",
    response_model=LinesEstimateOut,
    responses=PROBLEMS,
)
async def estimate_lines(
    exploration_id: UUID,
    body: LinesEstimateIn,
    session: SessionDep,
    studio: VoiceStudioDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> LinesEstimateOut:
    """What each line costs, and their total against the caps (nothing is written)."""
    await ExplorationService(session, ui).get(exploration_id)
    planned = await studio.plan(body.set, _lines(body))
    estimate = await guard.estimate_usd(
        lines_usd(planned), confirm_above_usd=ui.confirm_above_usd, scope="lab"
    )
    return LinesEstimateOut(
        lines_usd=[float(p.priced.usd) for p in planned],
        estimated_usd=float(estimate.usd),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if estimate.blocking is None else estimate.blocking.scope,
        requires_confirmation=estimate.requires_confirmation,
        confirm_above_usd=float(estimate.confirm_above_usd),
    )


@router.post(
    "/explorations/{exploration_id}/lines",
    status_code=202,
    response_model=LinesOut,
    responses=PROBLEMS,
)
async def launch_lines(
    exploration_id: UUID,
    body: LinesIn,
    session: SessionDep,
    studio: VoiceStudioDep,
    runner: GenerationRunnerDep,
    guard: BudgetGuardDep,
    launcher: LauncherDep,
    user: UserDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Has the voices speak (Idempotency-Key required): one generation per line, in order.
    With `group_id`, the lines replace those of the same `index` in an earlier dialogue."""
    if idem.key is None:
        raise InvalidInput("a launch needs an Idempotency-Key header", field="Idempotency-Key")
    if (replay := await idem.replay(session)) is not None:
        return replay
    explorations = ExplorationService(session, ui)
    exploration = await explorations.get(exploration_id, lock=True)
    planned = await studio.plan(body.set, _lines(body))
    check_launch(
        await guard.estimate_usd(
            lines_usd(planned), confirm_above_usd=ui.confirm_above_usd, scope="lab"
        ),
        body.confirm_usd,
    )
    launch_id, group_id, rows = await studio.create(
        exploration, body.set, planned, created_by=user, group_id=body.group_id
    )
    await explorations.touch(exploration)
    out = LinesOut(
        launch_id=launch_id, group_id=group_id, generations=[GenerationOut.of(g, []) for g in rows]
    )
    response = await idem.respond(session, 202, out)
    await start_together(
        launch_id, rows, session=session, launcher=launcher, runner=runner, idem=idem
    )
    log.info("lab.lines_launched", launch_id=str(launch_id), set=body.set, lines=len(rows))
    return response
