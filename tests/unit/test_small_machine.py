"""What FFmpeg does fits on the worker's machine: 1 GB, a shared processor (ST-30)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from studio_core.config import MediaConfig, load_assets_config
from studio_core.media import MediaTools

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
WATCHED = """#!{python}
import fcntl, os, resource, subprocess, sys
log = {log!r}
def say(*words):
    with open(log, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        print(*words, file=f)
say("start", os.getpid())
code = subprocess.run([{program!r}, *sys.argv[1:]]).returncode
say("end", os.getpid(), resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024)
sys.exit(code)
"""


def watched(tmp_path: Path) -> tuple[MediaTools, Path]:
    """FFmpeg as it is, its beginning, its end and its memory in MB written down."""
    config = load_assets_config(CONFIG_DIR).media
    log = tmp_path / "log.txt"
    log.touch()
    program = tmp_path / "ffmpeg-watched"
    program.write_text(WATCHED.format(python=sys.executable, log=str(log), program="ffmpeg"))
    program.chmod(0o755)
    return MediaTools(config.model_copy(update={"ffmpeg": str(program)})), log


def most_at_once(log: Path) -> int:
    running = most = 0
    for line in log.read_text().splitlines():
        running += 1 if line.startswith("start") else -1
        most = max(most, running)
    return most


async def still(path: Path, rgb: tuple[int, int, int], size: str = "1536x2752") -> Path:
    colour = "0x{:02x}{:02x}{:02x}".format(*rgb)
    await MediaTools(MediaConfig()).ffmpeg(
        *("-f", "lavfi", "-i", f"color={colour}:s={size}", "-frames:v", "1", str(path))
    )
    return path


async def test_images_that_arrive_together_wait_their_turn(tmp_path: Path) -> None:
    media, log = watched(tmp_path)
    source = await still(tmp_path / "one.png", (200, 60, 60), "768x1376")
    info = await media.probe(source)
    # Two services of the same process, each with its own tools.
    other = MediaTools(media.config)
    await asyncio.gather(
        *(
            (media if n % 2 else other).thumbnail(source, tmp_path / f"{n}.jpg", info)
            for n in range(12)
        )
    )
    assert log.read_text().count("end") == 12
    assert most_at_once(log) == media.config.quick_at_once == 2


async def test_the_films_wait_for_each_other_and_not_the_images(tmp_path: Path) -> None:
    media, log = watched(tmp_path)
    film = ("-f", "lavfi", "-i", "color=red:s=64x64:d=1", "-f", "null", "-")
    await asyncio.gather(*(media.ffmpeg(*film) for _ in range(3)))
    assert most_at_once(log) == media.config.films_at_once == 1


async def test_time_spent_waiting_is_not_counted(tmp_path: Path) -> None:
    slow = tmp_path / "slow"
    slow.write_text("#!/bin/sh\nsleep 0.4\n")
    slow.chmod(0o755)
    media = MediaTools(MediaConfig(ffmpeg=str(slow), render_timeout_s=1, films_at_once=1))
    await asyncio.gather(*(media.ffmpeg() for _ in range(4)))  # the last one waits 1.2 s


async def test_the_animatic_of_fourteen_large_images_fits_in_memory(tmp_path: Path) -> None:
    media, log = watched(tmp_path)
    colours = [(20 + 15 * n, 230 - 15 * n, 90) for n in range(14)]
    images = [(await still(tmp_path / f"in-{n}.png", c), 1.5) for n, c in enumerate(colours)]
    film = await media.slideshow(images, [], tmp_path / "animatic.mp4", width=540, height=960)
    info = await media.probe(film)
    assert info.duration_ms == pytest.approx(21_000, abs=60)
    assert (info.width, info.height) == (540, 960)
    for n in range(len(colours)):  # each at its time
        shown = await media.frame(film, tmp_path / f"out-{n}.png", at_s=1.5 * n + 0.75)
        seen = await media.raster(shown, 1, 1)
        far = [sum(abs(a - b) for a, b in zip(seen, c, strict=True)) for c in colours]
        assert far.index(min(far)) == n, (n, tuple(seen), colours[n])
    memory = [int(line.split()[2]) for line in log.read_text().splitlines() if "end" in line]
    assert max(memory) < 400
