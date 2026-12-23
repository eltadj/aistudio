"""Words as they are compared: what two spellings of the same line share."""

from __future__ import annotations

import re
import unicodedata

_WORD = re.compile(r"\S+")
_MARKS = re.compile(r"\[[^\]]*\]")  # [whispers]: how a line is said, for the voice only


def plain(text: str) -> str:
    """A word without its case, accents and punctuation."""
    flat = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in flat if c.isalnum())


def tokens(text: str) -> list[str]:
    """The words of a line as they are written, its marks of delivery left out. A sign alone
    (« — », « ? ») stays with the word before it."""
    found: list[str] = []
    for word in _WORD.findall(_MARKS.sub(" ", text)):
        if found and not plain(word):
            found[-1] = f"{found[-1]} {word}"
        else:
            found.append(word)
    return found


__all__ = ["plain", "tokens"]
