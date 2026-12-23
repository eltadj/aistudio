"""Whether everybody stands where the view of a shot puts them (docs/plan.md 15; ticket M9-03).

A person framed the shot on the stage of its place (M9-02): the camera gives where each one
falls in the picture, `compiler/contracts.py` makes predicates of it, and here they are held
against where the figures of the clip are when the shot opens. Later they walk, or the camera
turns, and nothing is wrong. Without a tracker, the judge answers the same predicates by eye.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from studio_core.config import PlacesConfig
from studio_core.ir.shot import Predicate, ShotIR
from studio_core.stages.model import Placed


@dataclass(frozen=True)
class Seat:
    """A predicate on somebody's place, and what the clip shows."""

    shot_id: str
    predicate: Predicate
    x: float  # where they are, 0 at the left edge, 1 at the right one
    against: float  # where they should be; for `left_of`, where the other one is
    right: bool
    confidence: float  # that it is wrong, when it is


def side_of(x: float) -> str:
    """The part of the picture, for somebody who looks at it."""
    return "left" if x < 0.4 else "right" if x > 0.6 else "middle"


def read_places(
    shots: Sequence[ShotIR],
    views: Mapping[str, Sequence[Placed]],
    opening: Mapping[tuple[str, UUID], float],
    config: PlacesConfig,
) -> list[Seat]:
    """`opening`: where each figure was seen when each shot opened. Somebody who was not seen
    is missing, not misplaced: that is said elsewhere."""
    out: list[Seat] = []
    for shot in shots:
        ids = {p.entity.slug: p.entity.entity_id for p in shot.placements}
        wanted = {p.entity_id: p.x for p in views.get(shot.shot_id, ())}
        for predicate in shot.contract.pre:
            x = opening.get((shot.shot_id, predicate.subject.entity_id))
            if x is None:
                continue
            if predicate.kind == "left_of":
                other = ids.get(predicate.value)
                at = opening.get((shot.shot_id, other)) if other else None
                off = None if at is None else x - at
                limit = 0.0
            elif predicate.kind == "at_mark":
                at = wanted.get(predicate.subject.entity_id)
                off = None if at is None else abs(x - at)
                limit = config.off_by
            else:
                continue
            if at is None or off is None:
                continue
            sure = min(1.0, 0.5 + config.sure_per_width * max(0.0, off - limit))
            out.append(Seat(shot.shot_id, predicate, x, at, off <= limit, round(sure, 3)))
    return out


def said_by(wrong: Iterable[tuple[str, Predicate]]) -> set[tuple[str, str]]:
    """Among these wrong predicates, by shot, those another one already says: two people the
    wrong way round are not also each off their mark."""
    every = list(wrong)
    turned = {
        (shot_id, slug)
        for shot_id, p in every
        if p.kind == "left_of"
        for slug in (p.subject.slug, p.value)
    }
    return {
        (shot_id, p.predicate_id)
        for shot_id, p in every
        if p.kind == "at_mark" and (shot_id, p.subject.slug) in turned
    }


def at_fault(seats: Sequence[Seat]) -> list[Seat]:
    """One defect per mistake."""
    wrong = [s for s in seats if not s.right]
    told = said_by((s.shot_id, s.predicate) for s in wrong)
    return [s for s in wrong if (s.shot_id, s.predicate.predicate_id) not in told]


__all__ = ["Seat", "at_fault", "read_places", "said_by", "side_of"]
