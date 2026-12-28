"""Everything that is heard in a film, mixed to the sample (ADR 0026, TM-02).

    strips   each stretch of sound: which file, from where, when in the film, its fades. The
             sound of a clip may start before its image and go on after it
    ducking  how loud a music stays while somebody speaks
    Mixer    all of them added up

`strips` and `ducking` are pure, and the browser works them out the same way to play the film
before it is made (`apps/web/lib/film-sound.ts`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import NDArray

from studio_core.post.timeline import Cut, Timeline

if TYPE_CHECKING:
    from studio_core.config import PostConfig, TableConfig
    from studio_core.post.captions import Caption

SAMPLE_RATE = 48_000
Points = list[tuple[float, float]]  # (when, how loud), a straight line between two of them


@dataclass(frozen=True)
class Strip:
    source: str  # the sha256 of its file
    at: float  # in the film, in seconds
    start: float  # in the file
    seconds: float  # in the film
    speed: float = 1
    volume: float = 1
    fade_in: float = 0
    fade_out: float = 0
    loop: bool = False
    duck: bool = False
    voice: bool = False  # the sound of a clip


def strips(timeline: Timeline, config: PostConfig) -> list[Strip]:
    """What is heard, in the order of the film: the clips, then the sounds laid on it."""
    fps, cuts = timeline.fps, timeline.cuts
    starts, short, overlap = timeline.starts(), config.fade_ms / 1000, config.table.overlap_s
    found = []
    for run in timeline.runs():
        cut, end = run.cut, cuts[run.last]
        volume = cut.piece.volume if cut.piece else 1
        if not cut.moves or volume <= 0:
            continue
        after = cuts[run.last + 1] if run.last + 1 < len(cuts) else None
        at, seconds = starts[run.first] / fps, run.frames / fps
        lead, tail = _side(cut, "lead") / fps, _side(end, "tail") / fps
        fade_in = fade_out = short
        if lead > 0:
            fade_in = overlap
        if tail > 0:
            fade_out = overlap
        first = run.first == 0
        if cut.join.kind == "dissolve" and not first:
            fade_in = max(fade_in, cut.join.frames / fps)
        elif cut.join.kind in ("black", "white"):
            fade_in = max(fade_in, cut.join.frames / fps / (1 if first else 2))
        if after is not None and after.join.kind == "dissolve":
            mixed = after.join.frames / fps
            tail, fade_out = max(tail, mixed), max(fade_out, mixed)
        elif after is not None and after.join.kind in ("black", "white"):
            fade_out = max(fade_out, after.join.frames / fps / 2)
        strip = _within(
            Strip(
                source=cut.sha256,
                at=at - lead,
                start=cut.start / fps - lead * cut.speed,
                seconds=seconds + lead + tail,
                speed=cut.speed,
                volume=volume,
                fade_in=fade_in,
                fade_out=fade_out,
                voice=True,
            ),
            cut.seconds,
            timeline.seconds,
        )
        if strip is not None:
            found.append(strip)
    for laid in timeline.sounds:
        sound = laid.sound
        strip = _within(
            Strip(
                source=laid.sha256,
                at=sound.at / fps,
                start=sound.start / fps,
                seconds=sound.frames / fps,
                volume=sound.volume,
                fade_in=max(sound.fade_in / fps, short),
                fade_out=max(sound.fade_out / fps, short),
                loop=sound.loop,
                duck=sound.duck,
            ),
            laid.seconds,
            timeline.seconds,
        )
        if strip is not None and strip.volume > 0:
            found.append(strip)
    return found


def _side(cut: Cut, name: str) -> int:
    return int(getattr(cut.piece, name)) if cut.piece else 0


def _within(strip: Strip, length: float, film: float) -> Strip | None:
    """Nothing before the film or its file, nothing after them. `length` 0: not known."""
    late = max(-strip.at, -strip.start / strip.speed, 0)
    at, start = strip.at + late, strip.start + late * strip.speed
    end = min(strip.at + strip.seconds, film)
    if length and not strip.loop:
        end = min(end, at + (length - start) / strip.speed)
    seconds = end - at
    if seconds < 0.01:
        return None
    return replace(
        strip,
        at=round(at, 6),
        start=round(max(start, 0), 6),
        seconds=round(seconds, 6),
        fade_in=round(min(strip.fade_in, seconds / 2), 6),
        fade_out=round(min(strip.fade_out, seconds / 2), 6),
    )


def ducking(captions: Sequence[Caption], config: TableConfig) -> Points:
    """How loud what gives way to the voices is, all along the film."""
    low, ramp = 10 ** (config.duck_db / 20), config.duck_ramp_s
    spans: list[list[float]] = []
    for c in sorted(captions, key=lambda c: c.start_s):
        if spans and c.start_s - spans[-1][1] < config.duck_gap_s + 2 * ramp:
            spans[-1][1] = max(spans[-1][1], c.end_s)
        else:
            spans.append([c.start_s, c.end_s])
    points: Points = []
    for start, end in spans:
        points += [(start - ramp, 1.0), (start, low), (end, low), (end + ramp, 1.0)]
    return [(round(t, 6), round(v, 6)) for t, v in points]


Samples = NDArray[np.float32]  # one row a sample, two columns: left and right
BLOCK = 10 * SAMPLE_RATE  # worked out ten seconds at a time: the worker has little memory


class Mixer:
    """Everything added up, one stretch after the other, none kept once it is in."""

    def __init__(
        self, timeline: Timeline, captions: Sequence[Caption], config: TableConfig
    ) -> None:
        self.total = timeline.frames * SAMPLE_RATE // timeline.fps
        self.ending = min(timeline.ending * SAMPLE_RATE // timeline.fps, self.total)
        self.film: Samples = np.zeros((self.total, 2), dtype=np.float32)
        self.quiet = ducking(captions, config)

    def add(self, strip: Strip, data: bytes) -> None:
        """`data`: its samples (48 kHz, stereo, 16 bits), already at its speed."""
        found = np.frombuffer(data[: len(data) // 4 * 4], dtype="<i2").reshape(-1, 2)
        first = round(strip.at * SAMPLE_RATE)
        count = min(round(strip.seconds * SAMPLE_RATE), self.total - first)
        if len(found) == 0:
            return
        if not strip.loop:
            count = min(count, len(found))
        for start in range(0, count, BLOCK):
            at = np.arange(start, min(start + BLOCK, count))
            level = self._level(strip, at) * (strip.volume / 32768)
            sound = found[at % len(found)] * level[:, None]
            self.film[first + start : first + start + len(at)] += sound.astype(np.float32)

    def _level(self, strip: Strip, at: NDArray[np.int64]) -> NDArray[np.float64]:
        """How loud each sample is: it comes in, it goes out, it gives way to a voice."""
        seconds = at / SAMPLE_RATE
        level = np.ones(len(at))
        if strip.fade_in:
            level = np.minimum(level, seconds / strip.fade_in)
        if strip.fade_out:
            level = np.minimum(level, (strip.seconds - seconds) / strip.fade_out)
        level = np.clip(level, 0, 1)
        if strip.duck and self.quiet:
            when, how = zip(*self.quiet, strict=True)
            level *= np.interp(strip.at + seconds, when, how)
        return level

    def pcm(self) -> bytes:
        """As many samples as the film has, in the format they came in. Voices and music added up
        never saturate: the whole is brought down, the final level is set later."""
        if self.ending:
            self.film[self.total - self.ending :] *= np.linspace(
                1, 0, self.ending, dtype=np.float32
            )[:, None]
        peak = max(float(self.film.max(initial=0)), -float(self.film.min(initial=0)))
        self.film *= 32767 * min(1.0, 0.98 / peak if peak else 1.0)
        out: bytes = self.film.astype("<i2").tobytes()
        return out


__all__ = ["SAMPLE_RATE", "Mixer", "Points", "Strip", "ducking", "strips"]
