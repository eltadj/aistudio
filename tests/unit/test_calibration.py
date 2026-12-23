"""M9-05: how sure to be of a clip, learned from the decisions of a person."""

from __future__ import annotations

import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from studio_core.learning.calibration import (
    Curve,
    Decision,
    bins,
    calibrate,
    error,
    is_rising,
    isotonic,
)

SAID = st.floats(0, 1, allow_nan=False)
DECISIONS = st.lists(st.builds(Decision, SAID, st.booleans()), min_size=1, max_size=60)


def pairs(*rows: tuple[float, int, int]) -> list[Decision]:
    """(said, kept, refused)"""
    return [
        Decision(said, kept) for said, yes, no in rows for kept in [*[True] * yes, *[False] * no]
    ]


def test_steps_out_of_order_are_pooled() -> None:
    """What was kept less often though the studio was surer is one step with the one before."""
    curve = isotonic(pairs((0.2, 1, 3), (0.5, 3, 1), (0.6, 1, 3), (0.9, 4, 0)), prior=0)
    assert curve.points == ((0.2, 0.25), (0.5, 0.5), (0.6, 0.5), (0.9, 1.0))
    assert curve(0.1) == 0.25 and curve(0.55) == 0.5 and curve(1) == 1
    assert curve(0.35) == pytest.approx(0.375)


def test_three_clips_kept_in_a_row_are_not_a_certainty() -> None:
    assert isotonic(pairs((0.9, 3, 0)), prior=1)(0.9) == pytest.approx(3.5 / 4)


@given(DECISIONS, SAID, SAID)
def test_the_order_of_two_clips_never_changes(
    decisions: list[Decision], a: float, b: float
) -> None:
    curve = isotonic(decisions)
    assert is_rising(curve)
    low, high = sorted((a, b))
    assert 0 <= curve(low) <= curve(high) <= 1


def test_the_error_is_how_far_the_words_are_from_the_facts() -> None:
    told = pairs((0.95, 6, 4), (0.45, 1, 1))
    assert error(told, 10) == pytest.approx((10 * 0.35 + 2 * 0.05) / 12)
    assert [(round(b.said, 2), b.kept, b.n) for b in bins(told, 10)] == [
        (0.45, 0.5, 2),
        (0.95, 0.6, 10),
    ]


def test_an_overconfident_studio_is_corrected_on_clips_it_had_not_seen() -> None:
    """It says 0.9 where one clip in two is kept: the error is measured, then smaller."""
    dice = random.Random(7)
    said = [dice.uniform(0.3, 1) for _ in range(600)]
    decisions = [Decision(s, dice.random() < 0.6 * s) for s in said]
    found = calibrate(decisions, folds=5, count=10, prior=1)
    assert found.n == 600 and found.better
    assert found.error_before > 0.15 and found.error_after < 0.08
    assert found.curve(0.95) == pytest.approx(0.57, abs=0.1)
    assert sum(b.n for b in found.after) == 600


def test_a_studio_that_is_right_is_left_alone() -> None:
    """The regression is worse than the words themselves: it is not used."""
    found = calibrate(pairs((0.05, 1, 19), (0.95, 19, 1)), folds=5, count=10, prior=1)
    assert found.error_before < 1e-9 and not found.better


def test_a_curve_of_one_point_says_the_same_everywhere() -> None:
    assert [Curve(((0.5, 0.7),))(x) for x in (0, 0.5, 1)] == [0.7, 0.7, 0.7]


def test_clips_said_alike_are_counted_together() -> None:
    """Whatever their order: the first one refused does not pull the others down with it."""
    low = [Decision(0.3, False)] * 8
    high = [Decision(0.9, n % 2 == 1) for n in range(20)]
    curve = isotonic([*low, *high], prior=0)
    assert (curve(0.3), curve(0.9)) == (0, 0.5)
    assert isotonic([*reversed(high), *low], prior=0) == curve
