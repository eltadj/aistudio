"""M5-02: the life of a take (docs/plan.md 13). A transition that is not listed is refused."""

from __future__ import annotations

import pytest

from studio_core.db import models
from studio_core.production.take_state import _OF_JOB, TRANSITIONS, UNDER_WAY, WATCHABLE


def test_every_state_is_known_and_leads_somewhere_known() -> None:
    assert set(TRANSITIONS) == set(models.TAKE_STATUSES)
    assert {to for ways in TRANSITIONS.values() for to in ways} <= set(models.TAKE_STATUSES)
    assert set(UNDER_WAY) | set(WATCHABLE) <= set(models.TAKE_STATUSES)
    assert set(_OF_JOB.values()) <= set(models.TAKE_STATUSES)


def test_every_state_can_be_reached_from_the_first() -> None:
    seen, turn = {"queued"}, {"queued"}
    while turn:
        turn = {to for state in turn for to in TRANSITIONS[state]} - seen
        seen |= turn
    assert seen == set(models.TAKE_STATUSES)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("queued", "accepted"),  # never accepted without a clip
        ("stored", "accepted"),  # nor before it was looked at
        ("abandoned", "queued"),  # given up for good: another take
        ("running", "queued"),
        ("failed_qc", "accepted"),
    ],
)
def test_no_short_cut(before: str, after: str) -> None:
    assert after not in TRANSITIONS[before]


def test_a_person_may_come_back_on_a_decision() -> None:
    assert "accepted" in TRANSITIONS["rejected"]
    assert "accepted" in TRANSITIONS["superseded"]
    assert "rejected" in TRANSITIONS["accepted"]
