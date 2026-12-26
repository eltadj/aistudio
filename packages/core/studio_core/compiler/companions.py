"""Which images of an episode a new one is drawn after (ADR 0023; ticket ST-45). Pure.

Drawn alone, each image invents its own cut of the same dress and its own place for the same
dresser. So a shot takes along the frames that show what it must keep:

1. the nearest shot before it with the most in common: the same people in the same clothes, the
   same place;
2. another one before it, for what the first does not show; else the first of the scene, so the
   room is remembered from its beginning and not only from the last image.

A shot waits for the ones it is drawn after. They are always before it: nothing ever waits in a
circle. The first shot of all waits for nobody; drawn again later, it looks at the ones after it.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from studio_core.ir.base import EntityRef
from studio_core.ir.continuity import ContinuitySheet
from studio_core.ir.shot import ShotIR


@dataclass(frozen=True)
class Companion:
    """A shot already drawn, and what it has in common with the new one."""

    shot_id: str
    people: tuple[EntityRef, ...] = ()  # in the same clothes
    place: bool = False

    @property
    def weight(self) -> int:
        return len(self.people) + int(self.place)


def companions_of(
    shot_id: str,
    sheet: ContinuitySheet,
    shots: Sequence[ShotIR],
    at_most: int,
    *,
    among: Collection[str] | None = None,
    later: Collection[str] = (),
) -> list[Companion]:
    """The shots this one is drawn after, the best first. `among`: those that may be used
    (all of them by default). `later`: those after it that are drawn, for want of any before."""
    order = [s.shot_id for s in shots]
    here = order.index(shot_id)
    before = [_shared(s, shots[here], sheet) for s in shots[:here]]
    found = [c for c in before if c.weight and (among is None or c.shot_id in among)]
    if not found:
        after = [_shared(s, shots[here], sheet) for s in shots[here + 1 :] if s.shot_id in later]
        found = [c for c in reversed(after) if c.weight]
    if not found or at_most <= 0:
        return []
    near = {c.shot_id: n for n, c in enumerate(found)}  # the last one is the nearest
    chosen = [max(found, key=lambda c: (c.weight, near[c.shot_id]))]
    while len(chosen) < at_most:
        left = [c for c in found if c not in chosen]
        if not left:
            break
        seen = {p.entity_id for c in chosen for p in c.people}
        placed = any(c.place for c in chosen)
        _, _, best = max((_adds(c, seen, placed), near[c.shot_id], c) for c in left)
        chosen.append(best if _adds(best, seen, placed) else left[0])  # else how the scene began
    return chosen


def _adds(companion: Companion, seen: Collection[UUID], placed: bool) -> int:
    """What it shows that the ones already chosen do not."""
    people = sum(p.entity_id not in seen for p in companion.people)
    return people + int(companion.place and not placed)


def _shared(other: ShotIR, shot: ShotIR, sheet: ContinuitySheet) -> Companion:
    looks = {k.look_id for k in sheet.worn(shot.shot_id)}
    return Companion(
        other.shot_id,
        people=tuple(k.entity for k in sheet.worn(other.shot_id) if k.look_id in looks),
        place=other.location.entity_id == shot.location.entity_id,
    )


__all__ = ["Companion", "companions_of"]
