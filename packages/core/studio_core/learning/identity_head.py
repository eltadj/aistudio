"""Telling the characters of a universe apart (docs/plan.md 15; ticket M9-04).

The embedder was made for every image there is: two drawings of the same person at night look
closer to each other, to it, than the same person by day and by night. A head is one matrix that
keeps, of its vectors, what tells these characters apart. It learns from figures cut out of
clips a person kept, with a triplet loss: somebody is closer to themself than to anybody else,
by a margin, the hardest case first.

It is measured the way it is used, by the likeness of a figure to the official references of
each character, on clips it has never seen, against what the vectors say alone. It is only used
when it is better. Its likeness is told on the scale of the settings (`identity` in
config/qc.yaml), so their limits mean the same with and without it.

Pure module: numbers in, numbers out, always the same for the same input.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property

import numpy as np
import numpy.typing as npt

from studio_core.config import HeadConfig, IdentityConfig

Matrix = npt.NDArray[np.float64]
Vector = npt.NDArray[np.float64]
Numbers = npt.NDArray[np.int64]
Flags = npt.NDArray[np.bool_]


@dataclass(frozen=True)
class Figure:
    """Somebody cut out of an image. `group`: the clip it comes from; two figures of one clip
    look alike whoever they are, so they are never on both sides of a measure."""

    who: str
    group: str
    vector: Sequence[float]
    right: bool = True  # False: a person said that this is not them


@dataclass(frozen=True)
class Separation:
    """How well somebody is told from everybody else. `gap`: the distance between « them » and
    « somebody else », in spreads of the likeness. `mistakes`: the part taken for the other, at
    the limit where both mistakes are as frequent."""

    gap: float
    mistakes: float
    limit: float  # that limit
    low: float  # nearly everybody (95 %) looks like themself more than this

    def beats(self, other: Separation, by: float) -> bool:
        return self.gap > other.gap * (1 + by) and self.mistakes <= other.mistakes


def _unit(x: Matrix) -> Matrix:
    norms: Matrix = np.linalg.norm(x, axis=-1, keepdims=True)
    out: Matrix = x / np.maximum(norms, 1e-12)
    return out


@dataclass(frozen=True)
class IdentityHead:
    """`scale`: (likeness in the space of the head, likeness told) points, rising."""

    weights: Matrix  # what is kept x what the embedder gives
    scale: tuple[tuple[float, float], ...] = ((-1.0, -1.0), (1.0, 1.0))

    def project(self, vectors: Sequence[Sequence[float]] | Matrix) -> Matrix:
        return _unit(_unit(np.asarray(vectors, dtype=np.float64)) @ self.weights.T)

    def tell(self, raw: float) -> float:
        return float(np.interp(raw, self._xs, self._ys))

    @cached_property
    def _xs(self) -> list[float]:
        return [x for x, _ in self.scale]

    @cached_property
    def _ys(self) -> list[float]:
        return [y for _, y in self.scale]


@dataclass(frozen=True)
class Trained:
    head: IdentityHead
    before: Separation  # the vectors alone
    after: Separation  # through the head
    figures: int  # learned from
    seen_after: int  # measured on
    better: bool


def _middle(x: Matrix) -> Vector:
    out: Vector = _unit(_unit(x).mean(axis=0, keepdims=True))[0]
    return out


def separation(own: Vector, others: Vector) -> Separation:
    """`own`: how much each figure looks like themself; `others`: like each other person."""
    spread = float(np.sqrt((own.var() + others.var()) / 2))
    gap = float(own.mean() - others.mean()) / max(spread, 1e-9)
    limits = np.unique(np.concatenate([own, others]))
    missed = np.searchsorted(np.sort(own), limits, side="left") / len(own)
    taken = 1 - np.searchsorted(np.sort(others), limits, side="left") / len(others)
    at = int(np.argmin(np.abs(missed - taken) + 1e-6 * (missed + taken)))
    return Separation(
        gap=gap,
        mistakes=float((missed[at] + taken[at]) / 2),
        limit=float(limits[at]),
        low=float(np.quantile(own, 0.05)),
    )


def measure(
    figures: Sequence[Figure],
    references: Mapping[str, Sequence[Sequence[float]]],
    head: IdentityHead | None = None,
) -> Separation:
    """The likeness of each figure to the middle of the official references of everybody."""

    def seen(vectors: Sequence[Sequence[float]]) -> Matrix:
        x = np.asarray(vectors, dtype=np.float64)
        return _unit(x) if head is None else head.project(x)

    people = sorted(references)
    middles = np.stack([_middle(seen(references[p])) for p in people])
    likeness = seen([f.vector for f in figures]) @ middles.T
    mine = np.array([[f.who == p and f.right for p in people] for f in figures])
    return separation(likeness[mine], likeness[~mine])


def _split(figures: Sequence[Figure], one_in: int) -> tuple[list[Figure], list[Figure]]:
    """The clips learned from, and those kept to measure: one in `one_in`, for each person."""
    groups: dict[str, list[str]] = {}
    for f in figures:
        of = groups.setdefault(f.who, [])
        if f.group not in of:
            of.append(f.group)
    kept_aside = {
        group
        for of in groups.values()
        for n, group in enumerate(of)
        if (len(of) > 1 and n % one_in == one_in - 1) or (len(of) < one_in and n == len(of) - 1)
    }
    return (
        [f for f in figures if f.group not in kept_aside],
        [f for f in figures if f.group in kept_aside],
    )


def _learn(x: Matrix, who: Numbers, right: Flags, c: HeadConfig) -> Matrix:
    """The triplet loss on the hardest cases, by gradient descent (Adam)."""
    _, _, directions = np.linalg.svd(x - x.mean(axis=0), full_matrices=False)
    w: Matrix = directions[: c.kept].copy()  # where the figures differ the most, to start with
    first, second = np.zeros_like(w), np.zeros_like(w)
    same = (who[:, None] == who[None, :]) & right[:, None] & right[None, :]
    np.fill_diagonal(same, False)
    # Somebody else, or a figure a person said is not them.
    other = (who[:, None] != who[None, :]) | ~right[None, :]
    asks = np.flatnonzero(right & same.any(axis=1) & other.any(axis=1))
    if not len(asks):
        return w
    for step in range(1, c.steps + 1):
        y = x @ w.T
        size = np.maximum(np.linalg.norm(y, axis=1, keepdims=True), 1e-12)
        z = y / size
        near = z @ z.T
        friend = np.where(same, near, np.inf)[asks].argmin(axis=1)
        foe = np.where(other, near, -np.inf)[asks].argmax(axis=1)
        wrong = c.margin + near[asks, foe] - near[asks, friend] > 0
        a, p, n = asks[wrong], friend[wrong], foe[wrong]
        if not len(a):
            break
        pull = np.zeros_like(z)
        np.add.at(pull, a, z[n] - z[p])
        np.add.at(pull, n, z[a])
        np.add.at(pull, p, -z[a])
        pull /= len(asks)
        slope = ((pull - z * (pull * z).sum(axis=1, keepdims=True)) / size).T @ x
        first = 0.9 * first + 0.1 * slope
        second = 0.999 * second + 0.001 * slope**2
        w -= c.rate * (first / (1 - 0.9**step)) / (np.sqrt(second / (1 - 0.999**step)) + 1e-8)
    return w


def train(
    figures: Sequence[Figure],
    references: Mapping[str, Sequence[Sequence[float]]],
    config: HeadConfig,
    limits: IdentityConfig,
) -> Trained:
    """Learn to tell these people apart. `references`: their official images, whose middle is
    what a figure is compared with."""
    learned, aside = _split(figures, config.one_clip_in)
    names = {p: n for n, p in enumerate(sorted(references))}
    x = np.asarray([f.vector for f in learned], dtype=np.float64)
    official = [(p, v) for p in sorted(references) for v in references[p]]
    x = _unit(np.concatenate([x, np.asarray([v for _, v in official], dtype=np.float64)]))
    who = np.array([names[f.who] for f in learned] + [names[p] for p, _ in official])
    right = np.array([f.right for f in learned] + [True] * len(official))
    head = IdentityHead(_learn(x, who, right, config))
    before, after = measure(aside, references), measure(aside, references, head)
    # At the limit between two people, « min_likeness »; where nearly everybody is, « drift_below ».
    limit = after.limit
    low = max(after.low, limit + 0.05 * (1 - limit))
    scale = (
        (-1.0, 0.0),
        (limit, limits.min_likeness),
        (low, limits.drift_below),
        (1.0, 1.0),
    )
    return Trained(
        head=IdentityHead(head.weights, scale),
        before=before,
        after=after,
        figures=len(learned),
        seen_after=len(aside),
        better=after.beats(before, config.min_gain),
    )


__all__ = [
    "Figure",
    "IdentityHead",
    "Separation",
    "Trained",
    "measure",
    "separation",
    "train",
]
