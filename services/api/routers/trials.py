"""« Quel modèle filme le mieux ? » (docs/plan.md 15; ADR 0020): what each video model is worth,
its trial clips launched by a person, their price first, and what the night may spend on them."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from services.api.deps import (
    GenerationRunnerDep,
    HumanDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.launching import check_launch
from services.api.schemas import AssetOut, CapUsageOut
from services.api.studio import StudioDep
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import InvalidInput, OrchestratorUnavailable, ProviderUnavailable
from studio_core.lab.orchestration import GenerationFailure, TrialClip
from studio_core.learning.canaries import Due
from studio_core.providers.base import ModelCapabilities
from studio_core.providers.budget import Estimate

router = APIRouter(prefix="/model-trials", tags=["learning"], dependencies=[Depends(require_user)])


class TrialShareOut(BaseModel):
    right: int
    clips: int


class FilmModelOut(BaseModel):
    """A video model that can film an episode."""

    id: str
    name: str
    first: bool = Field(description="It films when nothing says that another does better")
    usd_per_s: float
    trials: TrialShareOut
    clips: TrialShareOut = Field(description="Of episodes: kept, the first time it filmed them")
    known: float = Field(description="How many clips speak for it, a trial one weighing less")
    dear: bool = Field(description="Too dear to be chosen by itself, whatever it does")
    round_usd: float = Field(description="Every trial shot once, judged")


class TrialOut(BaseModel):
    id: UUID
    model: str
    status: str = Field(description="`filming`, `judged` or `failed`")
    right: bool | None = Field(description="Without a fault; none until it is judged")
    wrong: list[str]
    clip: AssetOut | None
    at: datetime


class TrialShotOut(BaseModel):
    """A shot every model films, and who films those like it in the episodes."""

    label: str
    says: str
    chosen: str = Field(description="The model that films this kind of shot, by its name")
    last: list[TrialOut] = Field(description="The last clip of each model")


class ModelTrialsOut(BaseModel):
    ready: bool = Field(description="Claude, who judges the clips, is there")
    needed: float = Field(description="Clips that speak for a model before it is compared")
    every_days: int
    seconds: int = Field(description="The length of a trial clip")
    running: int
    night_usd: float | None = Field(description="What the night may spend; none: nothing")
    max_night_usd: float
    models: list[FilmModelOut]
    shots: list[TrialShotOut]


class TrialsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    models: list[str] = Field(min_length=1, max_length=20)
    confirm_usd: float | None = Field(default=None, ge=0)


class TrialsEstimateOut(BaseModel):
    clips: int
    estimated_usd: float
    caps: list[CapUsageOut]
    blocking: Literal["episode", "lab", "daily"] | None
    requires_confirmation: bool
    confirm_above_usd: float


class NightIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    usd: float | None = Field(gt=0, description="None: nothing is tried at night")


def _name(model: ModelCapabilities) -> str:
    return model.label or model.backend_id


def _share(found: Sequence[bool]) -> TrialShareOut:
    return TrialShareOut(right=sum(found), clips=len(found))


async def _out(session: SessionDep, deps: StudioDeps) -> ModelTrialsOut:
    trials = deps.trials()
    report = await trials.report(session)
    names = {f.model.backend_id: _name(f.model) for f in report.films}
    o, a = models.GenerationOutput, models.Asset
    ids = [t.generation_id for shot in report.shots for t in shot.last]
    rows = await session.execute(
        select(o.generation_id, a)
        .join(a, a.id == o.asset_id)
        .where(o.generation_id.in_(ids), o.index == 0)
    )
    films = {generation_id: asset for generation_id, asset in rows}
    return ModelTrialsOut(
        ready=trials.ready,
        needed=trials.config.needed,
        every_days=trials.config.every_days,
        seconds=trials.canaries.set.seconds,
        running=report.running,
        night_usd=None if report.night_usd is None else float(report.night_usd),
        max_night_usd=trials.config.max_night_usd,
        models=[
            FilmModelOut(
                id=f.model.backend_id,
                name=_name(f.model),
                first=f.first,
                usd_per_s=f.model.cost.usd_per_unit,
                trials=_share(f.trials),
                clips=_share(f.clips),
                known=f.known,
                dear=f.dear,
                round_usd=float(f.round_usd),
            )
            for f in report.films
        ],
        shots=[
            TrialShotOut(
                label=s.label,
                says=s.says,
                chosen=_name(s.chosen),
                last=[
                    TrialOut(
                        id=t.id,
                        model=names[t.backend_id],
                        status=t.status,
                        right=t.is_right,
                        wrong=t.wrong,
                        clip=AssetOut.of(films[t.generation_id])
                        if t.generation_id in films
                        else None,
                        at=t.created_at,
                    )
                    for t in s.last
                ],
            )
            for s in report.shots
        ],
    )


@router.get("", response_model=ModelTrialsOut)
async def read_trials(session: SessionDep, deps: StudioDep) -> ModelTrialsOut:
    return await _out(session, deps)


async def _priced(deps: StudioDeps, body: TrialsIn, ui: UiConfigDep) -> tuple[list[Due], Estimate]:
    trials = deps.trials()
    if not trials.ready:
        raise ProviderUnavailable("Claude is not configured: nobody could judge", retryable=False)
    dues = trials.round(body.models)
    return dues, await deps.guard.estimate_usd(
        sum((d.usd for d in dues), Decimal(0)), confirm_above_usd=ui.confirm_above_usd, scope="lab"
    )


@router.post("/estimate", response_model=TrialsEstimateOut)
async def estimate_trials(body: TrialsIn, deps: StudioDep, ui: UiConfigDep) -> TrialsEstimateOut:
    """What filming and judging every trial shot with these models would cost at most."""
    dues, estimate = await _priced(deps, body, ui)
    cap = estimate.blocking
    return TrialsEstimateOut(
        clips=len(dues),
        estimated_usd=float(estimate.usd),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if cap is None else cap.scope,
        requires_confirmation=estimate.requires_confirmation,
        confirm_above_usd=float(estimate.confirm_above_usd),
    )


@router.post("", status_code=202, response_model=ModelTrialsOut)
async def launch_trials(
    body: TrialsIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    runner: GenerationRunnerDep,
    ui: UiConfigDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> ModelTrialsOut | JSONResponse:
    """Every trial shot, filmed by these models then judged by Claude."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    dues, estimate = await _priced(deps, body, ui)
    check_launch(estimate, body.confirm_usd)
    trials = deps.trials()
    opened = await trials.open(session, dues, by=user)
    done = await idem.respond(session, 202, await _out(session, deps))
    await session.commit()  # the workflow reads the rows
    clips = [TrialClip(str(o.trial_id), str(o.generation_id)) for o in opened]
    try:
        await launcher.start_trials(uuid4(), clips, trials.config.at_once)
    except OrchestratorUnavailable as exc:
        k = models.IdempotencyKey
        await session.execute(delete(k).where(k.principal == idem.principal, k.key == idem.key))
        await session.commit()
        failure = GenerationFailure(code=exc.code, message=exc.detail, retryable=True)
        for one in opened:
            await runner.finish(one.generation_id, "failed", failure)
            await trials.judge(one.trial_id)  # nothing to look at: written as such, free
        raise
    return done


@router.put("/night", response_model=ModelTrialsOut)
async def set_night(
    body: NightIn, session: SessionDep, deps: StudioDep, user: HumanDep
) -> ModelTrialsOut:
    """What the night may spend on models it never tried, or tried long ago."""
    trials = deps.trials()
    if body.usd is not None and body.usd > trials.config.max_night_usd:
        raise InvalidInput(f"at most {trials.config.max_night_usd:g} $ a night", field="usd")
    await trials.set_night(session, None if body.usd is None else Decimal(str(body.usd)), by=user)
    return await _out(session, deps)
