"""Text search shared by the mentions and the library (docs/plan.md 17.5, 17.13).

Searches ignore accents and case (`fold`), and `match_rank` says how well a name answers
what was typed: exact, prefix, word prefix, slug, substring, then similarity for typos.
"""

from __future__ import annotations

import unicodedata
from difflib import SequenceMatcher

# Rank of a match, best first.
EXACT, PREFIX, WORD_PREFIX, SLUG, SUBSTRING, SIMILAR = range(6)


def fold(text: str) -> str:
    """Lower case without accents: "Élodie" and "elodie" are the same search."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).strip()


def match_rank(query: str, name: str, slug: str, min_similarity: float) -> int | None:
    """How `name` (or `slug`) answers `query`, both already folded; None when it does not."""
    if not query:
        return SUBSTRING
    if name == query:
        return EXACT
    if name.startswith(query):
        return PREFIX
    if any(word.startswith(query) for word in name.replace("-", " ").split()):
        return WORD_PREFIX
    if query in slug:
        return SLUG
    if query in name:
        return SUBSTRING
    # A typo: compare with the start of the name, as long as what was typed.
    head = name[: max(len(query), 1)]
    if SequenceMatcher(None, query, head).ratio() >= min_similarity:
        return SIMILAR
    return None
