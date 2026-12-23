"""When each shot of a clip is on screen (docs/plan.md 15; ticket M6-01).

A clip holds several shots, asked for with their lengths; the model cuts more or less when it
was told. `find_cuts` reads the changes of image (FFmpeg, on this machine, free), `align` says
which one opens which shot, `sample_times` which images are worth looking at.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from studio_core.config import CutsConfig
from studio_core.media import MediaTools

_FOUND = re.compile(r"pts_time:\s*([\d.]+).*?lavfi\.scene_score=([\d.]+)", re.S)


@dataclass(frozen=True)
class Cut:
    at_s: float
    score: float  # 0-1: how much the image changes


@dataclass(frozen=True)
class ShotWindow:
    """The stretch of the clip where a shot is on screen."""

    shot_id: str
    start_s: float
    end_s: float
    cut_seen: bool  # its first image was found, not only expected

    @property
    def seconds(self) -> float:
        return self.end_s - self.start_s


@dataclass(frozen=True)
class Alignment:
    windows: list[ShotWindow]
    unexpected: list[Cut]  # changes of image nobody asked for


async def find_cuts(media: MediaTools, clip: Path, config: CutsConfig) -> list[Cut]:
    """The changes of image of a clip, in order. Two in a row (a flash) count as the stronger."""
    said = await media.ffmpeg_says(
        *("-i", str(clip), "-an", "-vf"),
        # In colour: two images as bright as each other can still be two shots.
        f"scale={config.width_px}:-2,format=rgb24,select='gt(scene,{config.min_score})',metadata=print",
        *("-f", "null", "-"),
    )
    found: list[Cut] = []
    for at, score in _FOUND.findall(said):
        cut = Cut(round(float(at), 3), float(score))
        if found and cut.at_s - found[-1].at_s < config.min_gap_s:
            found[-1] = max(found[-1], cut, key=lambda c: c.score)
        else:
            found.append(cut)
    return found


def align(
    shots: Sequence[tuple[str, float]], cuts: Sequence[Cut], seconds: float, config: CutsConfig
) -> Alignment:
    """Which cut opens which shot. `shots`: their ids and the lengths asked for.

    Dynamic programming over the shots and the cuts, in order: giving a cut to a shot costs how
    far it is from the time expected, leaving a shot without one costs `missing_s`, leaving a
    cut aside costs `extra_s` times how strong it is.
    """
    asked = sum(d for _, d in shots)
    scale = seconds / asked if asked else 1.0
    expected, at = [], 0.0
    for _, length in shots[:-1]:
        at += length * scale
        expected.append(at)
    n, m = len(expected), len(cuts)
    infinite = float("inf")
    cost = [[infinite] * (m + 1) for _ in range(n + 1)]
    step: list[list[str]] = [[""] * (m + 1) for _ in range(n + 1)]
    cost[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            ways = []
            if i and j:
                off = abs(cuts[j - 1].at_s - expected[i - 1])
                if off <= config.max_shift_s:
                    ways.append((cost[i - 1][j - 1] + off, "given"))
            if i:
                ways.append((cost[i - 1][j] + config.missing_s, "missing"))
            if j:
                ways.append((cost[i][j - 1] + config.extra_s * cuts[j - 1].score, "extra"))
            if ways:
                cost[i][j], step[i][j] = min(ways)
    opens: list[Cut | None] = [None] * n
    unexpected: list[Cut] = []
    i, j = n, m
    while i or j:
        match step[i][j]:
            case "given":
                i, j = i - 1, j - 1
                opens[i] = cuts[j]
            case "missing":
                i -= 1
            case _:
                j -= 1
                unexpected.append(cuts[j])
    starts = [0.0]
    for cut, when in zip(opens, expected, strict=True):
        starts.append(max(cut.at_s if cut is not None else when, starts[-1]))
    ends = [*starts[1:], seconds]
    windows = [
        ShotWindow(shot_id, round(a, 3), round(max(a, b), 3), n == 0 or opens[n - 1] is not None)
        for n, ((shot_id, _), a, b) in enumerate(zip(shots, starts, ends, strict=True))
    ]
    return Alignment(windows, list(reversed(unexpected)))


def sample_times(
    windows: Sequence[ShotWindow], per_second: float, at_most: int, *, margin_s: float = 0.08
) -> list[tuple[str, float]]:
    """The images to look at: the first and the last of each shot, then as many between them as
    `per_second` asks, fewer when there would be more than `at_most` in all."""
    if not windows:
        return []
    wanted = [max(2, round(w.seconds * per_second) + 1) for w in windows]
    while sum(wanted) > at_most and max(wanted) > 2:
        wanted[wanted.index(max(wanted))] -= 1
    times: list[tuple[str, float]] = []
    for window, count in zip(windows, wanted, strict=True):
        margin = min(margin_s, window.seconds / 4)
        first, last = window.start_s + margin, window.end_s - margin
        for k in range(count):
            times.append((window.shot_id, round(first + (last - first) * k / (count - 1), 3)))
    return times


__all__ = ["Alignment", "Cut", "ShotWindow", "align", "find_cuts", "sample_times"]
