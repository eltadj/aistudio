"""Where the making of an episode is (docs/plan.md 12; ADR 0014).

`episodes.status` says the stage, `episodes.build` (`BuildState`) what a person or the last
step left there. Everything else is read from the shots, the clips and their generations.

    draft → planning → script_review → blocking → animatic_review → generating
          → final_review → publishing → published
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studio_core.db import models
from studio_core.errors import InvalidStateTransition, StudioError
from studio_core.ledger.lint.base import LintFinding
from studio_core.providers.explain import explain

Gate = Literal["script", "animatic", "final"]
Step = Literal["script", "shots", "storyboard", "animatic", "clips", "assembly", "publication"]
EpisodeStatus = Literal[
    "draft",
    "planning",
    "script_review",
    "blocking",
    "animatic_review",
    "generating",
    "paused_budget",
    "final_review",
    "publishing",
    "published",
    "abandoned",
]
GATE_OF: dict[str, Gate] = {
    "script_review": "script",
    "animatic_review": "animatic",
    "final_review": "final",
}
CLOSED: tuple[EpisodeStatus, ...] = ("publishing", "published", "abandoned")


class BuildProblem(BaseModel):
    """What stopped a step, in the creator's words; launching it again clears it."""

    model_config = ConfigDict(frozen=True)

    step: Step
    code: str
    message: str
    title: str | None = None
    hint: str | None = None
    retryable: bool = False

    @classmethod
    def of(cls, step: Step, exc: Exception) -> BuildProblem:
        known = isinstance(exc, StudioError)
        message = str(exc.detail if isinstance(exc, StudioError) else exc)
        said = explain(message)
        return cls(
            step=step,
            code=exc.code if isinstance(exc, StudioError) else "internal_error",
            message=message,
            title=said.title if said else None,
            hint=said.hint if said else None,
            retryable=bool(exc.retryable) if known and isinstance(exc, StudioError) else False,
        )


class ShotNote(BaseModel):
    """What the canon check says of a shot; no shot: of the whole list."""

    model_config = ConfigDict(frozen=True)

    shot: str | None = None
    finding: LintFinding


class BuildState(BaseModel):
    """`episodes.build`."""

    model_config = ConfigDict(extra="ignore")

    paused: bool = False
    target_seconds: int | None = None  # the length asked for; none: that of the series
    message: str = ""  # what the creator asks of the next writing of the script
    reply: str = ""  # what the showrunner said of the script it handed in
    change_set_id: UUID | None = None  # what the script under review changes in the canon
    findings: list[LintFinding] = Field(default_factory=list)  # of the script
    shot_notes: list[ShotNote] = Field(default_factory=list)  # of the shot list
    story_hash: str = ""  # the script the shots were made from
    asked: list[Step] = Field(default_factory=list)  # launched by a person, not finished yet
    animatic: str = ""  # the key of the animatic a person watched and approved
    problem: BuildProblem | None = None
    notes: dict[Gate, str] = Field(default_factory=dict)

    @classmethod
    def read(cls, episode: models.Episode) -> BuildState:
        return cls.model_validate(episode.build or {})

    def write(self, episode: models.Episode) -> None:
        episode.build = self.model_dump(mode="json")

    def ask(self, step: Step) -> None:
        if step not in self.asked:
            self.asked.append(step)
        if self.problem is not None and self.problem.step == step:
            self.problem = None

    def done(self, step: Step) -> None:
        self.asked = [s for s in self.asked if s != step]
        if self.problem is not None and self.problem.step == step:
            self.problem = None

    def failed(self, step: Step, exc: Exception) -> None:
        self.asked = [s for s in self.asked if s != step]
        self.problem = BuildProblem.of(step, exc)


def expect(episode: models.Episode, *statuses: EpisodeStatus) -> None:
    """The action asked for is one of this stage."""
    if episode.status not in statuses:
        raise InvalidStateTransition(
            f"L’épisode {episode.number} n’en est pas là ({episode.status})",
            episode_status=episode.status,
            expected=list(statuses),
        )


def event_payload(episode: models.Episode) -> dict[str, Any]:
    """`workflow.progress` on the live stream."""
    return {"episode_id": str(episode.id), "status": episode.status}


__all__ = [
    "CLOSED",
    "GATE_OF",
    "BuildProblem",
    "BuildState",
    "EpisodeStatus",
    "Gate",
    "ShotNote",
    "Step",
    "event_payload",
    "expect",
]
