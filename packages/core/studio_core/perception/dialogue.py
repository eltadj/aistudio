"""What was said against what was written (docs/plan.md 15; ticket M6-04).

The words heard in a clip (`speech.py`) are shared between the lines of its script, in order;
each line is then as wrong as the part of it that would have to be typed again. The speakers a
transcriber tells apart have no name: a voice that says the lines of two people, or a person
who speaks with two voices, is what can be seen without a voice print.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from studio_core.perception.speech import Word
from studio_core.perception.text import plain, tokens


@dataclass(frozen=True)
class Line:
    line_id: str
    shot_id: str
    speaker: str  # who says it, in the script
    text: str


@dataclass(frozen=True)
class SaidLine:
    line: Line
    heard: str
    distance: float  # 0: word for word; 1: nothing of it
    start_s: float | None
    end_s: float | None
    voice: str  # the speaker the transcriber heard the most in it


@dataclass(frozen=True)
class WrongVoice:
    line: Line
    reason: str  # "shared": the voice of somebody else; "changed": not their voice elsewhere
    other: str  # who that voice belongs to


def edit_distance(a: str, b: str) -> int:
    """Letters to add, remove or change to go from one to the other."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        before, row[0] = row[0], i
        for j, y in enumerate(b, start=1):
            before, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, before + (x != y))
    return row[-1]


def compare(lines: Sequence[Line], heard: Sequence[Word]) -> list[SaidLine]:
    """Each line of a clip and what was heard of it."""
    written = [(n, plain(w)) for n, line in enumerate(lines) for w in tokens(line.text)]
    said = [plain(w.text) for w in heard]
    owner: list[int | None] = [None] * len(said)
    blocks = SequenceMatcher(None, [w for _, w in written], said, autojunk=False).get_opcodes()
    for tag, a, b, c, d in blocks:
        if tag == "equal":
            for i, j in zip(range(a, b), range(c, d), strict=True):
                owner[j] = written[i][0]
        elif tag == "replace":
            for k, j in enumerate(range(c, d)):
                owner[j] = written[a + min(k * (b - a) // (d - c), b - a - 1)][0]
    # Words nobody wrote belong to the line being said when they are heard.
    for j in range(len(owner)):
        if owner[j] is None:
            following = next((o for o in owner[j + 1 :] if o is not None), None)
            owner[j] = owner[j - 1] if j and owner[j - 1] is not None else following
    out = []
    for n, line in enumerate(lines):
        mine = [w for w, o in zip(heard, owner, strict=True) if o == n]
        want = " ".join(w for m, w in written if m == n)
        got = " ".join(plain(w.text) for w in mine)
        voices = Counter(w.speaker for w in mine if w.speaker)
        out.append(
            SaidLine(
                line=line,
                heard=" ".join(w.text for w in mine),
                distance=min(1.0, edit_distance(want, got) / max(len(want), 1)),
                start_s=mine[0].start_s if mine else None,
                end_s=mine[-1].end_s if mine else None,
                voice=voices.most_common(1)[0][0] if voices else "",
            )
        )
    return out


def wrong_voices(said: Sequence[SaidLine], *, readable: float) -> list[WrongVoice]:
    """Lines said with the voice of somebody else, as far as the voices can be told apart. A
    line too badly heard (`distance` over `readable`) says nothing of who speaks."""
    clear = [s for s in said if s.voice and s.distance <= readable]
    by_person: dict[str, Counter[str]] = defaultdict(Counter)
    for s in clear:
        by_person[s.line.speaker][s.voice] += len(plain(s.line.text))
    if len(by_person) < 2:
        return []  # alone, a voice has nobody to be mistaken for
    usual = {who: voices.most_common(1)[0][0] for who, voices in by_person.items()}
    found = []
    for s in clear:
        others = [w for w, v in usual.items() if w != s.line.speaker and v == s.voice]
        if not others:
            continue
        reason = "shared" if usual[s.line.speaker] == s.voice else "changed"
        # Two people with one voice: the one who says the least is the wrong one.
        weight = {w: sum(by_person[w].values()) for w in [s.line.speaker, *others]}
        if reason == "shared" and weight[s.line.speaker] > min(weight[w] for w in others):
            continue
        found.append(WrongVoice(s.line, reason, others[0]))
    return found


__all__ = ["Line", "SaidLine", "WrongVoice", "compare", "edit_distance", "wrong_voices"]
