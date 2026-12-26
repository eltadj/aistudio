"""Which images of an episode a new one is drawn after (ADR 0023; ticket ST-45). Pure.

Drawn alone, each image invents its own cut of the same dress and its own place for the same
dresser. So a shot takes along the frames that show what it must keep:

1. the nearest shot before it with the most in common: the same people in the same clothes, the
   same place;
2. another one before it, for what the first does not show; else the first of the scene, so the
   room is remembered from its beginning and not only from the last image.

A shot waits for the ones it is drawn after. They are always before it: nothing ever waits in a
circle. The first shot of all waits for nobody; drawn again later, it looks at the ones after it.

Once filmed, a clip is looked at next to the shot before it and the shot after it (`beside`,
ST-47): what they must still have in common.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Literal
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


@dataclass(frozen=True)
class Beside:
    """The shot just before or just after a clip, and what must follow from one to the other."""

    when: Literal["before", "after"]
    shot_id: str
    people: tuple[EntityRef, ...] = ()  # in the same clothes
    place: bool = False
    at_once: bool = False  # one goes on where the other stops: light, hands and objects too


def beside(
    unit: Sequence[str], shots: Sequence[ShotIR], sheet: ContinuitySheet | None
) -> list[Beside]:
    """The neighbours of a clip, when something must follow. Without a sheet, only inside a
    scene: nobody wrote what changes from one scene to the next."""
    order = [s.shot_id for s in shots]
    first, last = order.index(unit[0]), order.index(unit[-1])
    found = []
    if first > 0 and (one := _next_to(shots[first - 1], shots[first], sheet, "before")):
        found.append(one)
    if last + 1 < len(shots) and (one := _next_to(shots[last], shots[last + 1], sheet, "after")):
        found.append(one)
    return found


def _next_to(
    earlier: ShotIR, later: ShotIR, sheet: ContinuitySheet | None, when: Literal["before", "after"]
) -> Beside | None:
    other = earlier if when == "before" else later
    same_scene = earlier.time.scene == later.time.scene
    if sheet is None:
        ids = {p.entity.entity_id for p in later.placements}
        both = [p.entity for p in earlier.placements if p.entity.entity_id in ids]
        people = tuple(both) if same_scene else ()
        place = same_scene and earlier.location.entity_id == later.location.entity_id
        at_once = False
    else:
        shared = _shared(earlier, later, sheet)
        people, place = shared.people, shared.place
        line = sheet.shot(later.shot_id)
        at_once = same_scene and place and line is not None and line.change == "none"
    return Beside(when, other.shot_id, people, place, at_once) if people or place else None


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


__all__ = ["Beside", "Companion", "beside", "companions_of"]
