"""The images of an episode, compared with each other (ADR 0023; tickets ST-46 and ST-48).

Claude looks at all of them together: one image per shot of the storyboard, then a few of every
shot of the finished film. It first says what it sees in each shot, person by person,
then what does not follow: a sentence such as « shoes: bare feet », written shot after shot, is
what makes the heels of the next one stand out. This pass refuses an answer that skipped a shot or
somebody; it is pure, the call itself is `agents/continuity.py`.

What was looked at is remembered shot by shot. A shot whose image changed, or that now follows
another one, is compared again, and what was said of it no longer holds.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from studio_core.compiler.continuity import Found, SheetInvalid, concerns_wrong, said_by
from studio_core.ir.continuity import ContinuityNote, ContinuityTopic

# What a taste may answer to: said, and never in the way of a film.
TASTE: frozenset[ContinuityTopic] = frozenset({"rhythm", "sound"})


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PersonSeen(_Answer):
    who: str
    face: str
    clothes: str
    shoes: str
    hair: str
    jewellery: str
    hands: str


class ShotSeen(_Answer):
    shot: str
    people: list[PersonSeen]
    furniture: str = Field(description="Each piece seen, on which side of the picture")
    light: str
    gesture: str


class BoardDraft(_Answer):
    shots: list[ShotSeen]
    problems: list[Found]


class FoundInFilm(Found):
    image: int = Field(description="The number of the image that shows it best; 0: none does")


class FilmDraft(_Answer):
    shots: list[ShotSeen]
    viewer: str = Field(description="What somebody who knows nothing understands, and asks")
    problems: list[FoundInFilm]


@dataclass(frozen=True)
class Moment:
    """An image of the film somebody looks at."""

    shot: str
    at_s: float


class Shown(BaseModel):
    """What a shot showed when it was looked at."""

    model_config = ConfigDict(frozen=True)

    shot: str
    sha256: str


class Reading(BaseModel):
    """An episode looked at as a whole, and what was said of it."""

    model_config = ConfigDict(extra="ignore")

    seen: list[Shown] = Field(default_factory=list)  # in the order of the film
    notes: list[ContinuityNote] = Field(default_factory=list)
    viewer: str = ""  # of a film: what somebody who knows nothing of it understands


def to_compare(reading: Reading | None, now: Sequence[Shown]) -> list[str]:
    """The shots to look at again: another picture, or another shot before it."""
    known = {} if reading is None else _joined(reading.seen)
    return [shot for shot, at in _joined(now).items() if known.get(shot) != at]


def _joined(shown: Sequence[Shown]) -> dict[str, tuple[str, str]]:
    """Each shot with its picture and the shot it follows."""
    before = ["", *(s.shot for s in shown)]
    return {s.shot: (s.sha256, previous) for s, previous in zip(shown, before, strict=False)}


def standing(reading: Reading | None, now: Sequence[Shown]) -> list[ContinuityNote]:
    """What was said and still holds: every shot it speaks of is as it was."""
    if reading is None:
        return []
    again, here = set(to_compare(reading, now)), {s.shot for s in now}
    return [n for n in reading.notes if set(n.shots) <= here and not again & set(n.shots)]


def lower_board(
    draft: BoardDraft,
    order: Sequence[str],
    people: Mapping[str, Sequence[str]],
    asked: Sequence[str],
) -> list[ContinuityNote]:
    """What Claude found. `order`: every shot; `asked`: those to describe; `people`: the slugs of
    who is on screen, by shot. Raises SheetInvalid with every error, to send back."""
    errors = [*_skipped(draft.shots, people, asked), *concerns_wrong(draft.problems, order)]
    if errors:
        raise SheetInvalid(errors)
    return said_by(draft.problems, order)


def _skipped(
    shots: Sequence[ShotSeen], people: Mapping[str, Sequence[str]], asked: Sequence[str]
) -> list[str]:
    """The shots and the people an answer said nothing of."""
    errors = []
    if [s.shot for s in shots] != list(asked):
        errors.append(f"shots: one entry per shot, in this order: {', '.join(asked)}")
    for seen in shots:
        told = {p.who for p in seen.people}
        for slug in people.get(seen.shot, ()):
            if slug not in told:
                errors.append(
                    f"shot {seen.shot}: say what you see of {slug}, or that they are not visible"
                )
    return errors


def lower_film(
    draft: FilmDraft,
    order: Sequence[str],
    people: Mapping[str, Sequence[str]],
    asked: Sequence[str],
    moments: Sequence[Moment],
) -> Reading:
    """The same of a finished film. `moments`: the images shown, in order, so a remark leads to
    the instant it speaks of."""
    errors = [*_skipped(draft.shots, people, asked), *concerns_wrong(draft.problems, order)]
    for n, c in enumerate(draft.problems, start=1):
        if not 0 <= c.image <= len(moments):
            errors.append(f"problem {n}: `image` goes from 1 to {len(moments)}, or 0")
    if not draft.viewer.strip():
        errors.append("viewer: say what somebody who knows nothing of it understands, and asks")
    if errors:
        raise SheetInvalid(errors)
    starts: dict[str, float] = {}
    for m in moments:
        starts.setdefault(m.shot, m.at_s)
    notes = []
    for c, said in zip(draft.problems, said_by(draft.problems, order), strict=True):
        at = moments[c.image - 1].at_s if c.image else starts.get(said.redo or said.shots[0])
        calm = said.topic in TASTE and said.severity in ("high", "blocker")
        severity = "medium" if calm else said.severity
        notes.append(said.model_copy(update={"at_s": at, "severity": severity}))
    return Reading(notes=notes, viewer=" ".join(draft.viewer.split()))


__all__ = [
    "TASTE",
    "BoardDraft",
    "FilmDraft",
    "FoundInFilm",
    "Moment",
    "PersonSeen",
    "Reading",
    "ShotSeen",
    "Shown",
    "lower_board",
    "lower_film",
    "standing",
    "to_compare",
]
