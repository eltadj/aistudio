"""Page « Qualité » (docs/plan.md 15; ADR 0019): how much what the studio says of a clip is worth,
and what it has learned from the decisions of a person. The night does it; a person may ask for
it at once, which is free."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from services.api.deps import HumanDep, SessionDep, require_user
from services.api.studio import StudioDep
from studio_core.db import models
from studio_core.learning.service import ConfidenceReport

router = APIRouter(tags=["learning"], dependencies=[Depends(require_user)])


class ConfidenceBinOut(BaseModel):
    """The clips the studio was about as sure of."""

    said: float = Field(description="What it said, on average, from 0 to 1")
    kept: float = Field(description="The part a person kept")
    clips: int


class CalibrationOut(BaseModel):
    learned_at: datetime
    decisions: int
    error_before: float = Field(description="How far what it said was from what happened, 0 to 1")
    error_after: float = Field(description="The same once corrected, on clips it had not seen")
    active: bool = Field(description="False: the correction would say it worse, it is not used")
    before: list[ConfidenceBinOut]
    after: list[ConfidenceBinOut]


class ShareOut(BaseModel):
    right: int
    clips: int


class LearningOut(BaseModel):
    decisions: int = Field(description="The clips a person decided on, that were checked before")
    needed: int = Field(description="From how many the studio corrects itself")
    calibration: CalibrationOut | None
    first_pass: ShareOut = Field(description="Clips whose first version was the right one")
    first_pass_days: int
    audits: ShareOut = Field(
        description="Clips the studio would have kept by itself, shown to a person all the same"
    )
    audit_share: float
    accept_at: float = Field(description="Sure enough to keep a clip by itself, in Autopilot")


def _calibration(row: models.Calibration) -> CalibrationOut:
    def out(found: list[dict[str, float]]) -> list[ConfidenceBinOut]:
        return [ConfidenceBinOut(said=b["said"], kept=b["kept"], clips=int(b["n"])) for b in found]

    return CalibrationOut(
        learned_at=row.created_at,
        decisions=row.decisions,
        error_before=row.error_before,
        error_after=row.error_after,
        active=row.active,
        before=out(row.bins["before"]),
        after=out(row.bins["after"]),
    )


def _out(report: ConfidenceReport, deps: StudioDep) -> LearningOut:
    assert deps.qc is not None
    return LearningOut(
        decisions=report.decided,
        needed=report.needed,
        calibration=None if report.calibration is None else _calibration(report.calibration),
        first_pass=ShareOut(right=sum(f.kept for f in report.first), clips=len(report.first)),
        first_pass_days=report.days,
        audits=ShareOut(right=sum(v.kept for v in report.audits), clips=len(report.audits)),
        audit_share=deps.qc.verdict.audit,
        accept_at=deps.qc.verdict.accept_at,
    )


@router.get("/learning")
async def read_learning(session: SessionDep, deps: StudioDep) -> LearningOut:
    """What the studio has learned so far, over every universe."""
    return _out(await deps.learn(session).confidence(), deps)


@router.post("/learning/run")
async def learn_now(session: SessionDep, deps: StudioDep, by: HumanDep) -> LearningOut:
    """What the night does, at once. It pays for nothing and decides nothing."""
    service = deps.learn(session)
    await service.calibrate()
    return _out(await service.confidence(), deps)
