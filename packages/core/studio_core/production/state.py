"""Where the making of an episode is (docs/plan.md 12; ADR 0014).

`episodes.status` says the stage, `episodes.build` (`BuildState`) what a person or the last
step left there. Everything else is read from the shots, the clips and their generations.

    draft → planning → script_review → blocking → animatic_review → generating
          → final_review → publishing → published
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.compiler.comparing import Reading, Shown, standing, to_compare
from studio_core.compiler.continuity import missing_outfits
from studio_core.db import models
from studio_core.errors import (
    AgentOutputInvalid,
    InvalidStateTransition,
    ProviderError,
    StudioError,
)
from studio_core.ir.continuity import ContinuityNote, ContinuitySheet
from studio_core.ledger.lint.base import LintFinding
from studio_core.providers.explain import UNEXPLAINED, explain
from studio_core.realtime import StreamEvent, publish

Gate = Literal["script", "animatic", "final"]
Step = Literal[
    "script",
    "shots",
    "continuity",
    "storyboard",
    "board_check",
    "animatic",
    "clips",
    "assembly",
    "film_check",
    "export",
    "publication",
]
# The steps Claude does: asked for, then done by `EpisodeBuild.think`.
THOUGHT: frozenset[Step] = frozenset({"script", "shots", "continuity", "board_check", "film_check"})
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
WATCHABLE: tuple[EpisodeStatus, ...] = ("final_review", "published")  # there is a whole film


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
        if said is None and (not known or isinstance(exc, ProviderError | AgentOutputInvalid)):
            said = UNEXPLAINED  # nothing written for a person: its words stay folded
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


class WayOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    intent: str


class Contradiction(BaseModel):
    """What the creator asked goes against the canon: the showrunner says so, and offers two
    ways out instead of a script."""

    model_config = ConfigDict(frozen=True)

    explanation: str
    options: list[WayOut]


class Release(BaseModel):
    """What a published episode is, whatever the settings become: its files, by name."""

    model_config = ConfigDict(frozen=True)

    montage: UUID  # assets, here and below
    moment: UUID | None = None  # a shot
    previews: dict[str, UUID] = Field(default_factory=dict)
    files: dict[str, UUID] = Field(default_factory=dict)


class Continuity(BaseModel):
    """What keeps the episode the same from one shot to the next (ADR 0023)."""

    model_config = ConfigDict(extra="ignore")

    # A sheet was asked for: nothing is drawn until it is there, or a person goes on without it.
    wanted: bool = False
    sheet: ContinuitySheet | None = None
    notes: list[ContinuityNote] = Field(default_factory=list)  # of the sheet
    message: str = ""  # what the creator asks to change in it
    board: Reading | None = None  # the storyboard, all its images compared (ST-46)
    film: Reading | None = None  # the finished film, watched as a whole (ST-48)
    # By note: who said it is meant to be so.
    intended: dict[str, str] = Field(default_factory=dict)

    @property
    def missing(self) -> bool:
        return self.wanted and self.sheet is None

    @property
    def of_sheet(self) -> list[ContinuityNote]:
        """What the sheet has to say: the clothes nobody has an image of, then what Claude found."""
        return [] if self.sheet is None else [*missing_outfits(self.sheet), *self.notes]

    @property
    def stopped(self) -> bool:
        """Nothing is drawn: the sheet is not there, or it says what a person must settle."""
        return self.missing or bool(self.blocking(self.of_sheet))

    def to_compare(self, board: Sequence[Shown]) -> list[str]:
        """The shots whose image nobody has compared with the others; none without a sheet."""
        return [] if self.sheet is None else to_compare(self.board, board)

    def of_board(self, board: Sequence[Shown]) -> list[ContinuityNote]:
        """What was said of the storyboard and still holds for its images."""
        return [] if self.sheet is None else standing(self.board, board)

    def to_watch(self, film: Sequence[Shown]) -> list[str]:
        """The shots of the film nobody has watched as they are, with those around them."""
        return to_compare(self.film, film)

    def of_film(self, film: Sequence[Shown]) -> list[ContinuityNote]:
        """What was said of the film and still holds for its clips."""
        return standing(self.film, film)

    def blocking(self, notes: Sequence[ContinuityNote]) -> list[ContinuityNote]:
        """Those that stop the episode until a person has answered."""
        return [n for n in notes if stops(n) and n.note_id not in self.intended]


def stops(note: ContinuityNote) -> bool:
    """A serious contradiction. A doubt is said, and stops nobody."""
    return note.verdict == "contradiction" and note.severity in ("high", "blocker")


class BuildState(BaseModel):
    """`episodes.build`."""

    model_config = ConfigDict(extra="ignore")

    paused: bool = False
    target_seconds: int | None = None  # the length asked for; none: that of the series
    message: str = ""  # what the creator asks of the next writing of the script
    reply: str = ""  # what the showrunner said of the script it handed in
    conflict: Contradiction | None = None  # why it wrote none
    before: str = "draft"  # the stage a script being written was asked from
    change_set_id: UUID | None = None  # what the script under review changes in the canon
    findings: list[LintFinding] = Field(default_factory=list)  # of the script
    shot_message: str = ""  # what the creator asks to change in the shot list
    shot_notes: list[ShotNote] = Field(default_factory=list)  # of the shot list
    # The script the shots were made from (StoryIR): what is compared when it changes.
    drawn: dict[str, Any] | None = None
    images: dict[str, UUID] = Field(default_factory=dict)  # by shot id: the one a person chose
    continuity: Continuity = Field(default_factory=Continuity)
    asked: list[Step] = Field(default_factory=list)  # launched by a person, not finished yet
    animatic: str = ""  # the key of the animatic a person watched and approved
    moment: UUID | None = None  # the shot of the strong moment, when a person chose it
    release: Release | None = None  # once published
    candidates: list[UUID] = Field(default_factory=list)  # the references it then proposed
    publisher: str = ""  # who said yes to the finished episode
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


async def progress(session: AsyncSession, episode: models.Episode, universe_id: UUID) -> None:
    """The episode moved: the console reads it again. Sent when the session commits."""
    await publish(
        session,
        StreamEvent(
            type="workflow.progress",
            universe_id=universe_id,
            data={"episode_id": str(episode.id), "status": episode.status},
        ),
    )


__all__ = [
    "CLOSED",
    "GATE_OF",
    "THOUGHT",
    "WATCHABLE",
    "BuildProblem",
    "BuildState",
    "Continuity",
    "Contradiction",
    "EpisodeStatus",
    "Gate",
    "ShotNote",
    "Step",
    "WayOut",
    "expect",
    "progress",
    "stops",
]
