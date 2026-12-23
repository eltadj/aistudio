"""Who is who in a clip, measured (docs/plan.md 15; ticket M6-02).

A tracker follows the figures of a clip (boxes over time, one vector per look at them); this
module says who each one is, by its likeness to the official references of everybody expected,
all at once (Hungarian assignment), and how that likeness goes along the clip. It needs a GPU
service: without one, the judge looks at the images instead (`judge.py`).

    ID_DRIFT         somebody stops looking like themself for a while
    ID_SWAP          two figures have each other's face, or trade it on the way
    MISSING_ENTITY   nobody on screen is the one expected
    EXTRA_ENTITY     a figure nobody expected
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Protocol
from uuid import UUID

from studio_core.assets.embeddings import cosine, normalize
from studio_core.config import IdentityConfig
from studio_core.perception.cuts import ShotWindow


@dataclass(frozen=True)
class Look:
    """A figure at one moment: where it is (x, y, w, h as parts of the image), and its vector."""

    at_s: float
    box: tuple[float, float, float, float]
    vector: Sequence[float]

    @property
    def centre_x(self) -> float:
        return self.box[0] + self.box[2] / 2


@dataclass(frozen=True)
class Track:
    track_id: int
    looks: list[Look]
    confidence: float  # that it is a figure at all
    sought: UUID | None = None  # whose description it was found with


@dataclass(frozen=True)
class Sought:
    """Somebody to look for."""

    entity_id: UUID
    slug: str
    words: str  # what they look like, in a few words, for the detector


@dataclass(frozen=True)
class Person(Sought):
    centroid: Sequence[float] = ()  # the middle of their official references


class Tracker(Protocol):
    model: str

    def price(self, seconds: float) -> float: ...

    async def tracks(self, clip: Path, sought: Sequence[Sought]) -> list[Track]:
        """The figures of a clip, each followed as long as it is seen."""
        ...


@dataclass(frozen=True)
class Finding:
    code: str
    shot_id: str
    entity_id: UUID | None
    start_s: float
    end_s: float
    confidence: float
    evidence: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Likeness:
    """How much somebody looks like themself, moment after moment."""

    entity_id: UUID
    curve: list[tuple[float, float]]  # (second, similarity)

    @property
    def mean(self) -> float:
        return sum(s for _, s in self.curve) / len(self.curve)


@dataclass(frozen=True)
class IdentityReading:
    findings: list[Finding]
    likeness: list[Likeness]
    placed: dict[tuple[str, UUID], float]  # where each one stands in each shot (0 left, 1 right)
    opening: dict[tuple[str, UUID], float] = field(default_factory=dict)  # the same, as it opens
    tracks: dict[tuple[str, UUID], int] = field(default_factory=dict)  # which figure it is


def centroid(vectors: Sequence[Sequence[float]]) -> list[float]:
    total = [0.0] * len(vectors[0])
    for vector in vectors:
        for n, value in enumerate(normalize(vector)):
            total[n] += value
    return normalize(total)


def assign(cost: Sequence[Sequence[float]]) -> list[int | None]:
    """The column given to each row so that the sum is the smallest (Hungarian algorithm);
    None for the rows left over when there are more rows than columns."""
    rows = len(cost)
    columns = len(cost[0]) if rows else 0
    if not rows or not columns:
        return [None] * rows
    if rows > columns:
        turned = assign([[cost[r][c] for r in range(rows)] for c in range(columns)])
        given: list[int | None] = [None] * rows
        for c, r in enumerate(turned):
            if r is not None:
                given[r] = c
        return given
    u, v = [0.0] * (rows + 1), [0.0] * (columns + 1)
    row_of, way = [0] * (columns + 1), [0] * (columns + 1)
    for r in range(1, rows + 1):
        row_of[0], at = r, 0
        least = [float("inf")] * (columns + 1)
        used = [False] * (columns + 1)
        while True:
            used[at] = True
            current, delta, following = row_of[at], float("inf"), 0
            for c in range(1, columns + 1):
                if used[c]:
                    continue
                reduced = cost[current - 1][c - 1] - u[current] - v[c]
                if reduced < least[c]:
                    least[c], way[c] = reduced, at
                if least[c] < delta:
                    delta, following = least[c], c
            for c in range(columns + 1):
                if used[c]:
                    u[row_of[c]] += delta
                    v[c] -= delta
                else:
                    least[c] -= delta
            at = following
            if row_of[at] == 0:
                break
        while at:
            row_of[at], at = row_of[way[at]], way[at]
    out: list[int | None] = [None] * rows
    for c in range(1, columns + 1):
        if row_of[c]:
            out[row_of[c] - 1] = c - 1
    return out


Tell = Callable[[float], float]


def as_it_is(likeness: float) -> float:
    return likeness


def _likeness(looks: Sequence[Look], person: Person, tell: Tell) -> float:
    return sum(tell(cosine(k.vector, person.centroid)) for k in looks) / len(looks)


def _who(tracks: Sequence[list[Look]], people: Sequence[Person], tell: Tell) -> list[int | None]:
    """The person each track is, all at once."""
    return assign([[1 - _likeness(looks, p, tell) for p in people] for looks in tracks])


def read_identity(
    tracks: Sequence[Track],
    windows: Sequence[ShotWindow],
    expected: Mapping[str, Sequence[Person]],
    config: IdentityConfig,
    *,
    opening_s: float = 1.0,
    tell: Tell = as_it_is,
) -> IdentityReading:
    """`expected`: who must be on screen in each shot. `opening_s`: how long a shot opens.
    `tell`: what a likeness is worth, when the vectors come through a learned head (M9-04)."""
    findings: list[Finding] = []
    curves: dict[UUID, list[tuple[float, float]]] = {}
    placed: dict[tuple[str, UUID], float] = {}
    opening: dict[tuple[str, UUID], float] = {}
    which: dict[tuple[str, UUID], int] = {}
    for window in windows:
        people = list(expected.get(window.shot_id, ()))
        seen = []
        for track in tracks:
            looks = [k for k in track.looks if window.start_s <= k.at_s < window.end_s]
            if looks:
                seen.append((track, looks))
        given = (
            _who([looks for _, looks in seen], people, tell)
            if seen and people
            else [None] * len(seen)
        )
        found: dict[int, int] = {}  # person -> its place in `seen`
        for t, p in enumerate(given):
            if p is not None and _likeness(seen[t][1], people[p], tell) >= config.min_likeness:
                found[p] = t
        findings += _swaps(window, seen, people, found, config, tell)
        for p, person in enumerate(people):
            if p not in found:
                findings.append(
                    Finding(
                        "MISSING_ENTITY",
                        window.shot_id,
                        person.entity_id,
                        window.start_s,
                        window.end_s,
                        1 - max((_likeness(k, person, tell) for _, k in seen), default=0.0),
                        {"figures": len(seen)},
                    )
                )
                continue
            track, looks = seen[found[p]]
            which[window.shot_id, person.entity_id] = track.track_id
            curve = [(k.at_s, tell(cosine(k.vector, person.centroid))) for k in looks]
            curves.setdefault(person.entity_id, []).extend(curve)
            xs = [k.centre_x for k in looks]
            placed[window.shot_id, person.entity_id] = sum(xs) / len(xs)
            first = [k.centre_x for k in looks if k.at_s < window.start_s + opening_s]
            if first:  # else they come in later
                opening[window.shot_id, person.entity_id] = sum(first) / len(first)
            findings += _drifts(window, person, curve, config)
        for t, (track, looks) in enumerate(seen):
            if t not in found.values() and track.confidence > config.extra_confidence:
                findings.append(
                    Finding(
                        "EXTRA_ENTITY",
                        window.shot_id,
                        None,
                        looks[0].at_s,
                        looks[-1].at_s,
                        track.confidence,
                        {"box": list(looks[len(looks) // 2].box)},
                    )
                )
    likeness = [Likeness(who, sorted(curve)) for who, curve in curves.items()]
    return IdentityReading(findings, likeness, placed, opening, which)


def _swaps(
    window: ShotWindow,
    seen: Sequence[tuple[Track, list[Look]]],
    people: Sequence[Person],
    found: Mapping[int, int],
    config: IdentityConfig,
    tell: Tell,
) -> list[Finding]:
    """Two figures with each other's face: found with the description of one, looking like the
    other; or whose faces trade places between the two halves of the shot."""
    pairs: set[tuple[int, int]] = set()
    of = {t: p for p, t in found.items()}
    index = {p.entity_id: n for n, p in enumerate(people)}
    for t, p in of.items():
        asked = seen[t][0].sought
        q = index.get(asked) if asked is not None else None
        if q is None or q == p or q not in found:
            continue
        if seen[found[q]][0].sought == people[p].entity_id:
            pairs.add((min(p, q), max(p, q)))
    middle = (window.start_s + window.end_s) / 2
    halves = []
    for early in (True, False):
        part = {t: [k for k in seen[t][1] if (k.at_s < middle) == early] for t in of}
        known = [t for t, looks in part.items() if looks]
        who = _who([part[t] for t in known], people, tell) if known else []
        halves.append(dict(zip(known, who, strict=True)))
    for t, first in halves[0].items():
        second = halves[1].get(t)
        if first is None or second is None or first == second:
            continue
        back = next((o for o, w in halves[0].items() if w == second), None)
        if back is not None and halves[1].get(back) == first:
            pairs.add((min(first, second), max(first, second)))
    return [
        Finding(
            "ID_SWAP",
            window.shot_id,
            people[a].entity_id,
            window.start_s,
            window.end_s,
            config.swap_confidence,
            {"with": str(people[b].entity_id), "people": [people[a].slug, people[b].slug]},
        )
        for a, b in sorted(pairs)
    ]


def _drifts(
    window: ShotWindow, person: Person, curve: Sequence[tuple[float, float]], config: IdentityConfig
) -> list[Finding]:
    """The stretches where somebody does not look like themself, when they last."""
    out: list[Finding] = []
    run: list[tuple[float, float]] = []
    every = min((b[0] - a[0] for a, b in pairwise(curve)), default=0.0)
    for at, score in [*curve, (window.end_s, 1.0)]:
        if score < config.drift_below:
            run.append((at, score))
            continue
        if run and run[-1][0] - run[0][0] + every >= config.drift_at_least_s:
            lowest = min(s for _, s in run)
            out.append(
                Finding(
                    "ID_DRIFT",
                    window.shot_id,
                    person.entity_id,
                    run[0][0],
                    min(run[-1][0] + every, window.end_s),
                    min(1.0, 0.5 + (config.drift_below - lowest) / config.drift_below),
                    {"lowest": round(lowest, 3), "threshold": config.drift_below},
                )
            )
        run = []
    return out


__all__ = [
    "Finding",
    "IdentityReading",
    "Likeness",
    "Look",
    "Person",
    "Sought",
    "Track",
    "Tracker",
    "assign",
    "centroid",
    "read_identity",
]
