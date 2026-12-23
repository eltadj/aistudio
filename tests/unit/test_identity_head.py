"""M9-04: a head that tells the characters apart better than the middle of their references does.
The figures are drawn here: who somebody is weighs little in their vector, the light and the pose
of the clip a lot, as with an embedder made for every image."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from studio_core.config import load_learning_config, load_qc_config
from studio_core.learning.identity_head import (
    Figure,
    IdentityHead,
    Separation,
    measure,
    separation,
    train,
)

ROOT = Path(__file__).parents[2] / "config"
CONFIG = load_learning_config(ROOT).identity_head
LIMITS = load_qc_config(ROOT).identity
SIZE = 128
People = dict[str, list[list[float]]]


def drawn(seed: int, clips: int = 12, each: int = 10) -> tuple[list[Figure], People]:
    dice = np.random.default_rng(seed)
    axes = np.linalg.qr(dice.normal(size=(SIZE, SIZE)))[0]
    faces, scenes = axes[:8], axes[8:20]  # what tells people apart, what tells clips apart
    people = {name: 0.55 * dice.normal(size=8) @ faces for name in ("gus", "lila", "mira", "nour")}

    def figure(name: str, light: np.ndarray) -> list[float]:
        v = people[name] + light + 0.05 * dice.normal(size=SIZE)
        return [float(x) for x in v]

    def light() -> np.ndarray:
        found: np.ndarray = 1.1 * dice.normal(size=12) @ scenes
        return found

    references = {name: [figure(name, light()) for _ in range(3)] for name in people}
    figures = []
    for clip in range(clips):
        for name in people:
            scene = light()
            figures += [Figure(name, f"{name}-{clip}", figure(name, scene)) for _ in range(each)]
    return figures, references


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_head_separates_better_than_the_middle_of_the_references(seed: int) -> None:
    """Acceptance M9-04, on clips it has not learned from."""
    figures, references = drawn(seed)
    found = train(figures, references, CONFIG, LIMITS)
    assert (found.figures, found.seen_after) == (4 * 9 * 10, 4 * 3 * 10)
    assert found.after.gap > 1.5 * found.before.gap, (found.before, found.after)
    assert found.after.mistakes < found.before.mistakes
    assert found.better
    assert found.head.weights.shape == (64, SIZE)
    # And on clips made later still.
    later, _ = drawn(seed)
    assert measure(later, references, found.head).gap > measure(later, references).gap


def test_its_likeness_is_told_on_the_scale_of_the_settings() -> None:
    figures, references = drawn(1)
    found = train(figures, references, CONFIG, LIMITS)
    tell = found.head.tell
    assert tell(found.after.limit) == pytest.approx(LIMITS.min_likeness)
    assert tell(1) == 1 and tell(-1) == 0
    told = [tell(x) for x in np.linspace(-1, 1, 41)]
    assert told == sorted(told)
    # Nearly everybody who is themself is above the limit of a drift.
    assert tell(max(found.after.low, found.after.limit + 0.05)) >= LIMITS.drift_below - 1e-9


def test_vectors_that_already_tell_everybody_apart_stay_right() -> None:
    names = ("gus", "mira")
    base = np.eye(SIZE)
    dice = np.random.default_rng(4)
    figures = [
        Figure(name, f"{name}-{clip}", list(base[n] + 0.001 * dice.normal(size=SIZE)))
        for n, name in enumerate(names)
        for clip in range(8)
        for _ in range(5)
    ]
    references = {name: [list(base[n])] for n, name in enumerate(names)}
    found = train(figures, references, CONFIG, LIMITS)
    assert found.before.mistakes == found.after.mistakes == 0


def test_a_head_is_used_only_when_it_is_better() -> None:
    now = Separation(gap=2, mistakes=0.1, limit=0.5, low=0.6)
    assert Separation(gap=2.2, mistakes=0.1, limit=0.5, low=0.6).beats(now, by=0.05)
    assert not Separation(gap=2.05, mistakes=0.05, limit=0.5, low=0.6).beats(now, by=0.05)
    assert not Separation(gap=3, mistakes=0.12, limit=0.5, low=0.6).beats(now, by=0.05)


def test_a_figure_a_person_refused_is_kept_away() -> None:
    """The same clip, but the face is wrong: it must look less like them after than before."""
    figures, references = drawn(5)
    dice = np.random.default_rng(6)
    odd = 0.9 * dice.normal(size=SIZE)
    refused = [
        Figure("mira", f"refused-{n}", list(np.asarray(f.vector) + odd), right=False)
        for n, f in enumerate([f for f in figures if f.who == "mira"][:60])
    ]
    found = train([*figures, *refused], references, CONFIG, LIMITS)
    assert found.better

    def likeness(head: IdentityHead, vector: list[float]) -> float:
        middle = head.project(references["mira"]).mean(axis=0)
        return float(head.project([vector])[0] @ middle / np.linalg.norm(middle))

    mine = np.mean([likeness(found.head, list(f.vector)) for f in figures if f.who == "mira"])
    wrong = np.mean([likeness(found.head, list(f.vector)) for f in refused])
    assert wrong < mine - 0.2


def test_the_separation_of_two_crowds() -> None:
    own, others = np.array([0.9, 0.8, 0.7, 0.6]), np.array([0.5, 0.4, 0.3, 0.2])
    apart = separation(own, others)
    assert apart.mistakes == 0 and 0.5 < apart.limit <= 0.6
    mixed = separation(np.array([0.9, 0.8, 0.7, 0.3]), np.array([0.75, 0.4, 0.3, 0.2]))
    assert mixed.mistakes == pytest.approx(0.25) and mixed.gap < apart.gap
