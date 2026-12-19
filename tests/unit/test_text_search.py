"""U1-06: how a typed query ranks names (accents and case ignored), mentions and library."""

from __future__ import annotations

import pytest

from studio_core.config import MentionsConfig
from studio_core.text_search import (
    EXACT,
    PREFIX,
    SIMILAR,
    SLUG,
    SUBSTRING,
    WORD_PREFIX,
    fold,
    match_rank,
)

MIN = MentionsConfig().min_similarity


def rank(query: str, name: str, slug: str = "") -> int | None:
    return match_rank(fold(query), fold(name), fold(slug or name.lower()), MIN)


def test_fold_ignores_case_and_accents() -> None:
    assert fold("  Élodie ") == "elodie"
    assert fold("ÇA") == "ca"


@pytest.mark.parametrize(
    ("query", "name", "slug", "expected"),
    [
        ("mira", "Mira", "mira", EXACT),
        ("mi", "Mira", "mira", PREFIX),
        ("lau", "Moon Laundromat", "laundromat", WORD_PREFIX),
        ("sock", "red sock", "red-sock", WORD_PREFIX),
        ("romat", "Moon Laundromat", "laundromat", SLUG),
        ("dro", "Moon Laundromat", "moon", SUBSTRING),
        ("mria", "Mira", "mira", SIMILAR),
        ("elo", "Élodie", "elodie", PREFIX),
        ("zz", "Mira", "mira", None),
        ("", "Mira", "mira", SUBSTRING),
    ],
)
def test_match_rank(query: str, name: str, slug: str, expected: int | None) -> None:
    assert rank(query, name, slug) == expected
