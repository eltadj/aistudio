"""How sure to be of a clip (docs/plan.md 15; ticket M9-05).

The quality control says how sure it is that a person keeps a clip. Each decision says whether
it was right: an isotonic regression (pool adjacent violators) turns what it said into what
happened, without ever changing the order of two clips. How far the words are from the facts is
measured on decisions the regression has not seen, so the page never shows a flattered number.

Pure module, on (said, kept) pairs.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import accumulate, groupby, pairwise
from statistics import fmean


@dataclass(frozen=True, slots=True)
class Decision:
    """What the studio said of a clip, from 0 to 1, and whether a person kept it."""

    said: float
    kept: bool


@dataclass(frozen=True)
class Curve:
    """What to say instead: straight lines between the points, flat beyond the ends."""

    points: tuple[tuple[float, float], ...]

    def __call__(self, said: float) -> float:
        first, last = self.points[0], self.points[-1]
        if said <= first[0]:
            return first[1]
        if said >= last[0]:
            return last[1]
        n = bisect_right([x for x, _ in self.points], said)
        (x0, y0), (x1, y1) = self.points[n - 1], self.points[n]
        return y0 + (y1 - y0) * (said - x0) / (x1 - x0)


@dataclass
class _Block:
    low: float
    high: float
    kept: float
    n: int

    @property
    def share(self) -> float:
        return self.kept / self.n


def isotonic(decisions: Sequence[Decision], *, prior: float = 1.0) -> Curve:
    """The curve that never goes down and is the closest to what happened. `prior`: as many
    clips, half of them kept, added to each step: three clips kept in a row are not a certainty."""
    if not decisions:
        raise ValueError("no decision to learn from")
    blocks: list[_Block] = []
    said_alike = groupby(sorted(decisions, key=lambda d: d.said), key=lambda d: d.said)
    for said, alike in said_alike:  # whole, before it is compared with those below it
        kept = [d.kept for d in alike]
        blocks.append(_Block(said, said, float(sum(kept)), len(kept)))
        while len(blocks) > 1 and blocks[-2].share >= blocks[-1].share:
            last = blocks.pop()
            blocks[-1].high = last.high
            blocks[-1].kept += last.kept
            blocks[-1].n += last.n
    shares = accumulate(((b.kept + prior / 2) / (b.n + prior) for b in blocks), max)
    points: list[tuple[float, float]] = []
    for block, share in zip(blocks, shares, strict=True):
        points.append((block.low, share))
        if block.high > block.low:
            points.append((block.high, share))
    return Curve(tuple(points))


@dataclass(frozen=True, slots=True)
class Bin:
    """The clips the studio was about as sure of: what it said on average, and how many a
    person kept."""

    said: float
    kept: float
    n: int


def bins(decisions: Sequence[Decision], count: int) -> list[Bin]:
    held: list[list[Decision]] = [[] for _ in range(count)]
    for d in decisions:
        held[min(count - 1, int(d.said * count))].append(d)
    return [Bin(fmean(d.said for d in b), fmean(d.kept for d in b), len(b)) for b in held if b]


def error(decisions: Sequence[Decision], count: int) -> float:
    """The expected calibration error: how far, on average, what was said is from what
    happened. 0.1: « 80 % » meant 70 or 90."""
    if not decisions:
        raise ValueError("no decision to measure on")
    return sum(b.n * abs(b.said - b.kept) for b in bins(decisions, count)) / len(decisions)


def held_out(decisions: Sequence[Decision], folds: int, *, prior: float = 1.0) -> list[Decision]:
    """What the curve says of each clip when it has learned from the others only."""
    order = sorted(range(len(decisions)), key=lambda n: (decisions[n].said, n))
    fold_of = {n: place % folds for place, n in enumerate(order)}
    told: list[Decision] = []
    for fold in range(folds):
        seen = [d for n, d in enumerate(decisions) if fold_of[n] != fold]
        if not seen:
            continue
        curve: Callable[[float], float] = isotonic(seen, prior=prior)
        told += [
            Decision(curve(d.said), d.kept) for n, d in enumerate(decisions) if fold_of[n] == fold
        ]
    return told


@dataclass(frozen=True)
class Calibration:
    curve: Curve
    n: int
    error_before: float
    error_after: float  # on clips the curve had not seen
    before: list[Bin]
    after: list[Bin]

    @property
    def better(self) -> bool:
        return self.error_after < self.error_before


def calibrate(
    decisions: Sequence[Decision], *, folds: int, count: int, prior: float
) -> Calibration:
    told = held_out(decisions, folds, prior=prior)
    return Calibration(
        curve=isotonic(decisions, prior=prior),
        n=len(decisions),
        error_before=error(decisions, count),
        error_after=error(told, count),
        before=bins(decisions, count),
        after=bins(told, count),
    )


def is_rising(curve: Curve) -> bool:
    return all(a[0] <= b[0] and a[1] <= b[1] for a, b in pairwise(curve.points))


__all__ = [
    "Bin",
    "Calibration",
    "Curve",
    "Decision",
    "bins",
    "calibrate",
    "error",
    "held_out",
    "is_rising",
    "isotonic",
]
