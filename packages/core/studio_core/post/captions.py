"""The subtitles of an episode (docs/plan.md 18; ticket M8-03).

Their words are those of the script, never what a machine heard. Their time comes from the
sound: `place` finds each word of the script among the words heard in the clip
(`perception/speech.py`), and guesses the ones it does not find from their neighbours. Without
words heard, a line is spread over the parts of its shot where somebody speaks, else over the
shot itself.

    two lines at most, `max_chars` a line, away from what the applications draw over a video
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import TYPE_CHECKING

from studio_core.ir.edit import Title
from studio_core.perception.speech import Word
from studio_core.perception.text import plain, tokens

if TYPE_CHECKING:
    from studio_core.config import CaptionsConfig

_ENDS = (".", "!", "?", "…", ":", ";")


@dataclass(frozen=True)
class Spoken:
    """A line of the script and when it is said."""

    line_id: str
    words: tuple[Word, ...]
    heard: bool  # its words were found in the sound, not guessed

    @property
    def start_s(self) -> float:
        return self.words[0].start_s

    @property
    def end_s(self) -> float:
        return self.words[-1].end_s


@dataclass(frozen=True)
class Caption:
    start_s: float
    end_s: float
    lines: tuple[str, ...]
    line_id: str = ""

    @property
    def text(self) -> str:
        return " ".join(self.lines)


# ---------------------------------------------------------------- when each word is said
def place(
    lines: Sequence[tuple[str, str]],
    heard: Sequence[Word],
    windows: Sequence[tuple[float, float]],
    speaking: Sequence[tuple[float, float]] = (),
) -> list[Spoken]:
    """When each line (its id, its text) is said. `windows`: the time of its shot, used for
    what is not heard. `speaking`: when somebody speaks, if that is all there is to know."""
    script = [(n, word) for n, (_, text) in enumerate(lines) for word in tokens(text)]
    found = _match([plain(w) for _, w in script], heard)
    out: list[Spoken] = []
    for n, (line_id, _) in enumerate(lines):
        rows = [i for i, (m, _) in enumerate(script) if m == n]
        if not rows:
            continue
        words = [script[i][1] for i in rows]
        times = [found[i] for i in rows]
        known = sum(t is not None for t in times)
        if known * 2 >= len(words):
            out.append(Spoken(line_id, tuple(_fill(words, times)), heard=True))
            continue
        after = out[-1].end_s if out else 0.0
        same = [m for m, w in enumerate(windows) if w == windows[n]]
        start, end = _share(windows[n], same.index(n), lines, same, speaking)
        start = max(start, min(after, end - 0.1))
        out.append(Spoken(line_id, tuple(_spread(words, start, end)), heard=False))
    return out


def _match(script: Sequence[str], heard: Sequence[Word]) -> list[tuple[float, float] | None]:
    """The time of each word of the script found among the words heard, in order."""
    said = [plain(w.text) for w in heard]
    times: list[tuple[float, float] | None] = [None] * len(script)
    blocks = SequenceMatcher(None, script, said, autojunk=False).get_opcodes()
    for tag, a, b, c, d in blocks:
        # « replace » of the same length: heard a little differently (« laverie », « la verie »).
        if tag == "equal" or (tag == "replace" and b - a == d - c):
            for i, j in zip(range(a, b), range(c, d), strict=True):
                near = tag == "equal" or SequenceMatcher(None, script[i], said[j]).ratio() > 0.5
                if near:
                    times[i] = (heard[j].start_s, heard[j].end_s)
    return times


def _fill(words: Sequence[str], times: Sequence[tuple[float, float] | None]) -> list[Word]:
    """The words not found take the time between those around them, else a usual one."""
    usual = 0.3
    out: list[Word] = []
    n = 0
    while n < len(words):
        if (t := times[n]) is not None:
            out.append(Word(words[n], *t))
            n += 1
            continue
        stop = next((m for m in range(n, len(words)) if times[m] is not None), len(words))
        following = times[stop] if stop < len(words) else None
        start = out[-1].end_s if out else None
        if start is None:
            assert following is not None
            start = max(0.0, following[0] - usual * (stop - n))
        end = following[0] if following is not None else start + usual * (stop - n)
        out += _spread(words[n:stop], start, max(end, start))
        n = stop
    return out


def _spread(words: Sequence[str], start: float, end: float) -> list[Word]:
    """Words one after the other, each for a time in proportion to its length."""
    weights = [len(plain(w)) + 1 for w in words]
    total = sum(weights)
    out, at = [], start
    for word, weight in zip(words, weights, strict=True):
        till = at + (end - start) * weight / total
        out.append(Word(word, round(at, 3), round(till, 3)))
        at = till
    return out


def _share(
    window: tuple[float, float],
    rank: int,
    lines: Sequence[tuple[str, str]],
    same: Sequence[int],
    speaking: Sequence[tuple[float, float]],
) -> tuple[float, float]:
    """The part of a shot a line takes: its own stretch of speech when there is one for each
    line, else its share of the time somebody speaks."""
    lengths = [max(1, len(lines[m][1])) for m in same]
    inside = [(max(a, window[0]), min(b, window[1])) for a, b in speaking]
    inside = [(a, b) for a, b in inside if b - a > 0.05]
    if len(inside) == len(same):
        return inside[rank]
    start, end = (inside[0][0], inside[-1][1]) if inside else window
    before = sum(lengths[:rank]) / sum(lengths)
    till = sum(lengths[: rank + 1]) / sum(lengths)
    return start + (end - start) * before, start + (end - start) * till


# ---------------------------------------------------------------- what is written, and how
def wrap(text: str, max_chars: int, max_lines: int) -> tuple[str, ...] | None:
    """The text on one line, else on lines of about the same length; None: it does not fit."""
    if len(text) <= max_chars:
        return (text,)
    words = text.split()
    best: tuple[str, ...] | None = None
    for width in range(max((len(w) for w in words), default=1), max_chars + 1):
        rows, row = [], ""
        for word in words:
            if row and len(row) + 1 + len(word) > width:
                rows.append(row)
                row = word
            else:
                row = f"{row} {word}".strip()
        rows.append(row)
        if len(rows) <= max_lines:
            best = tuple(rows)
            break
    if best is None and len(words) == 1:
        return (words[0],)  # one word longer than a line
    return best


@dataclass(frozen=True)
class Chunk:
    """The words shown together, row by row, with the time of each."""

    line_id: str
    rows: tuple[tuple[Word, ...], ...]


def chunks(spoken: Sequence[Spoken], config: CaptionsConfig) -> list[Chunk]:
    """What is shown at a time: a line too long is cut where it breathes."""
    out: list[Chunk] = []
    for line in spoken:
        rest = list(line.words)
        while rest:
            fits = 1
            for n in range(1, len(rest) + 1):
                if wrap(_text(rest[:n]), config.max_chars, config.max_lines) is None:
                    break
                fits = n
            if fits < len(rest):
                stops = [n for n in range(1, fits + 1) if rest[n - 1].text.endswith(_ENDS)]
                commas = [n for n in range(1, fits + 1) if rest[n - 1].text.endswith(",")]
                cut = next((g[-1] for g in (stops, commas) if g and g[-1] * 2 >= fits), fits)
            else:
                cut = fits
            words, rest = rest[:cut], rest[cut:]
            texts = wrap(_text(words), config.max_chars, config.max_lines) or (_text(words),)
            rows, at = [], 0
            for text in texts:  # back to the words: each row takes as many as it has
                row: list[Word] = []
                while at < len(words) and len(_text([*row, words[at]])) <= len(text):
                    row.append(words[at])
                    at += 1
                rows.append(tuple(row))
            out.append(Chunk(line.line_id, tuple(rows)))
    return out


def captions(spoken: Sequence[Spoken], config: CaptionsConfig) -> list[Caption]:
    """What is shown, one caption after the other."""
    return settle(
        [
            Caption(
                c.rows[0][0].start_s,
                c.rows[-1][-1].end_s,
                tuple(_text(row) for row in c.rows),
                c.line_id,
            )
            for c in chunks(spoken, config)
        ],
        config,
    )


def settle(items: Sequence[Caption], config: CaptionsConfig) -> list[Caption]:
    """A short one stays long enough to be read, never over the next one."""
    out = sorted(items, key=lambda c: c.start_s)
    for n, caption in enumerate(out):
        after = out[n + 1].start_s if n + 1 < len(out) else None
        end = max(caption.end_s, caption.start_s + config.min_s)
        if after is not None:
            end = min(end, after)
        out[n] = replace(caption, start_s=round(caption.start_s, 3), end_s=round(end, 3))
    return [c for c in out if c.end_s > c.start_s]


def _text(words: Sequence[Word]) -> str:
    return " ".join(w.text for w in words)


def shifted(items: Sequence[Caption], seconds: float) -> list[Caption]:
    return [replace(c, start_s=c.start_s + seconds, end_s=c.end_s + seconds) for c in items]


# ---------------------------------------------------------------- files
def _clock(seconds: float, sep: str, digits: int) -> str:
    unit = 10**digits
    total = round(max(seconds, 0) * unit)
    whole, rest = divmod(total, unit)
    hours, minutes, secs = whole // 3600, whole // 60 % 60, whole % 60
    head = f"{hours:02d}" if digits == 3 else f"{hours}"
    return f"{head}:{minutes:02d}:{secs:02d}{sep}{rest:0{digits}d}"


def srt(items: Sequence[Caption]) -> str:
    blocks = [
        f"{n}\n{_clock(c.start_s, ',', 3)} --> {_clock(c.end_s, ',', 3)}\n" + "\n".join(c.lines)
        for n, c in enumerate(items, start=1)
    ]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def ass(
    items: Sequence[Caption],
    config: CaptionsConfig,
    *,
    width: int,
    height: int,
    titles: Sequence[Title] = (),
    fps: int = 24,
) -> str:
    """The same, drawn: white letters with a dark edge, centred between the margins. `titles`:
    what a person wrote over the images, where they put it."""
    side = min(width, height)
    safe = config.margins(width, height)
    size, edge = round(side * config.size), round(side * config.edge)
    style = (
        f"Style: Default,{config.font},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,"
        f"-1,0,0,0,100,100,0,0,1,{edge},{max(1, edge // 3)},2,"
        f"{round(width * safe.left)},{round(width * safe.right)},{round(height * safe.bottom)},1"
    )
    head = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        style,
        *(_TITLE.format(font=config.font, **look) for look in _LOOKS.values()),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    rows = [
        f"Dialogue: 0,{_clock(c.start_s, '.', 2)},{_clock(c.end_s, '.', 2)},Default,,0,0,0,,"
        + r"\N".join(_escape(row) for row in c.lines)
        for c in items
    ]
    rows += [_title(t, fps, width, height) for t in titles]
    return "\n".join([*head, *rows]) + "\n"


# The subtitle format counts a letter with the space above and under it, a page does not.
LETTER = 1.21  # Inter: ascender and descender, over the size of the letter
_TITLE = (
    "Style: {name},{font},100,&H00FFFFFF,&H00FFFFFF,{edge},{back},"
    "-1,0,0,0,100,100,0,0,{border},0,0,5,0,0,0,1"
)
_LOOKS = {
    "plain": {"name": "Plain", "border": 1, "edge": "&H00101010", "back": "&H64000000"},
    "band": {"name": "Band", "border": 3, "edge": "&H40101010", "back": "&H40101010"},
}


def _title(title: Title, fps: int, width: int, height: int) -> str:
    size = title.size * min(width, height)
    red, green, blue = (title.colour[n : n + 2] for n in (1, 3, 5))
    edge = size * (0.18 if title.look == "band" else 0.05)
    fade = round(min(title.fade, title.frames // 2) / fps * 1000)
    look = (
        f"{{\\an5\\pos({title.x * width:.0f},{title.y * height:.0f})\\fs{size * LETTER:.1f}"
        f"\\bord{edge:.1f}\\1c&H{blue}{green}{red}&"
        + (f"\\fad({fade},{fade})" if fade else "")
        + "}"
    )
    start, end = title.at / fps, (title.at + title.frames) / fps
    text = r"\N".join(_escape(row) for row in title.text.splitlines())
    return (
        f"Dialogue: 1,{_clock(start, '.', 2)},{_clock(end, '.', 2)},"
        f"{_LOOKS[title.look]['name']},,0,0,0,,{look}{text}"
    )


def _escape(text: str) -> str:
    """No line of a script is a command of the subtitle format."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


__all__ = [
    "Caption",
    "Chunk",
    "Spoken",
    "Word",
    "ass",
    "captions",
    "chunks",
    "place",
    "plain",
    "settle",
    "shifted",
    "srt",
    "tokens",
    "wrap",
]
