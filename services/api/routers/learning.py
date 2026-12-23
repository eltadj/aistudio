"""Page « Qualité » (docs/plan.md 15; ADR 0019): how much what the studio says of a clip is worth,
and what it has learned from the decisions of a person. The night does it; a person may ask for
it at once, which is free."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from services.api.deps import HumanDep, SessionDep, require_user
from services.api.studio import StudioDep
from studio_core.db import models
from studio_core.learning.heads import Heads
from studio_core.learning.references import Stage, Try
from studio_core.learning.service import ReferencesReport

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


class KnownOut(BaseModel):
    name: str
    figures: int = Field(description="Good images of them, from the clips a person decided on")


class LessonOut(BaseModel):
    learned_at: datetime
    figures: int
    mistakes_before: float = Field(description="Taken for somebody else, by the likeness alone")
    mistakes_after: float = Field(description="The same with what it learned, on unseen clips")
    active: bool = Field(description="False: it does not do better, it is not used")


class UniverseFacesOut(BaseModel):
    name: str
    slug: str
    people: list[KnownOut]
    lesson: LessonOut | None


class FacesOut(BaseModel):
    """Telling the characters of a universe apart (M9-04)."""

    measured: bool = Field(description="The service that follows the figures of a clip is there")
    needed: int = Field(description="Images of each character, for two of them at least")
    every_days: int
    universes: list[UniverseFacesOut]


class WayOut(BaseModel):
    label: str | None = Field(description="None: the rules the studio started with")
    share: ShareOut


class ReferenceChoiceOut(BaseModel):
    """Which images go with a clip: the rules, or what was learned (M9-06)."""

    stage: Stage = Field(
        description="`waiting` for enough decisions, `trial` of both, then what was learned is "
        "`kept` or `dropped`; `off`: nothing to try"
    )
    decided: int
    needed: int
    trial: int = Field(description="Clips of the test, those of the rules included")
    learned: ShareOut
    rules: ShareOut
    ways: list[WayOut]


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
    faces: FacesOut
    references: ReferenceChoiceOut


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


def _lesson(row: models.IdentityHead) -> LessonOut:
    return LessonOut(
        learned_at=row.created_at,
        figures=row.figures,
        mistakes_before=row.mistakes_before,
        mistakes_after=row.mistakes_after,
        active=row.active,
    )


def _share(tries: Sequence[Try]) -> ShareOut:
    return ShareOut(right=sum(t.kept for t in tries), clips=len(tries))


def _references(report: ReferencesReport) -> ReferenceChoiceOut:
    return ReferenceChoiceOut(
        stage=report.stage,
        decided=report.decided,
        needed=report.needed,
        trial=report.trial,
        learned=_share(report.learned),
        rules=_share(report.rules),
        ways=[WayOut(label=w.label, share=_share(w.tries)) for w in report.ways],
    )


async def _faces(session: SessionDep, deps: StudioDep) -> FacesOut:
    assert deps.learning is not None
    config, embedder = deps.learning.identity_head, deps.embedder
    found = await Heads(session).faces(embedder.model, config.max_figures) if embedder else []
    return FacesOut(
        measured=deps.tracker is not None and embedder is not None,
        needed=config.min_figures,
        every_days=config.every_days,
        universes=[
            UniverseFacesOut(
                name=u.name,
                slug=u.slug,
                people=[KnownOut(name=p.name, figures=p.figures) for p in u.people],
                lesson=_lesson(u.head) if u.head else None,
            )
            for u in found
        ],
    )


async def _out(session: SessionDep, deps: StudioDep) -> LearningOut:
    assert deps.qc is not None
    service = deps.learn(session)
    report = await service.confidence()
    return LearningOut(
        decisions=report.decided,
        needed=report.needed,
        calibration=None if report.calibration is None else _calibration(report.calibration),
        first_pass=ShareOut(right=sum(f.kept for f in report.first), clips=len(report.first)),
        first_pass_days=report.days,
        audits=ShareOut(right=sum(v.kept for v in report.audits), clips=len(report.audits)),
        audit_share=deps.qc.verdict.audit,
        accept_at=deps.qc.verdict.accept_at,
        faces=await _faces(session, deps),
        references=_references(await service.references()),
    )


@router.get("/learning")
async def read_learning(session: SessionDep, deps: StudioDep) -> LearningOut:
    """What the studio has learned so far, over every universe."""
    return await _out(session, deps)


@router.post("/learning/run")
async def learn_now(session: SessionDep, deps: StudioDep, by: HumanDep) -> LearningOut:
    """How sure to be of a clip, from every decision so far, without waiting for the night. It pays
    for nothing and decides nothing."""
    await deps.learn(session).calibrate()
    return await _out(session, deps)
