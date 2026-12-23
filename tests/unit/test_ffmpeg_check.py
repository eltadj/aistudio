"""ST-03: the FFmpeg check runs the real pipeline once, with the timeouts of config/assets.yaml,
and says which step failed or how long each one took."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from studio_core import health
from studio_core.config import MediaConfig
from studio_core.media import probe

ROOT = Path(__file__).resolve().parents[2]
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


@needs_ffmpeg
async def test_the_check_encodes_probes_normalises_and_extracts_a_frame() -> None:
    result = await health.check_ffmpeg(MediaConfig())
    assert result.ok, result.detail
    for step in ("clip", "probe", "normalise", "frame"):
        assert f"{step} " in result.detail
    assert result.detail.startswith("ffmpeg ok · ")


async def test_a_missing_binary_fails_with_its_name() -> None:
    result = await health.check_ffmpeg(MediaConfig(ffmpeg="ffmpeg-that-does-not-exist"))
    assert not result.ok
    assert "not on PATH: ffmpeg-that-does-not-exist" in result.detail


@needs_ffmpeg
async def test_a_failing_step_is_named_with_ffmpeg_s_message(tmp_path: Path) -> None:
    # A wrapper that fails like ffmpeg does when an encoder is missing.
    fake = tmp_path / "ffmpeg"
    fake.write_text("#!/bin/sh\necho 'Unknown encoder libx264' >&2\nexit 1\n")
    fake.chmod(0o755)
    result = await health.check_ffmpeg(MediaConfig(ffmpeg=str(fake)))
    assert not result.ok
    assert result.detail.startswith("RuntimeError: clip: ffmpeg failed: Unknown encoder libx264")


def still_running(pid_file: Path) -> bool:
    return Path(f"/proc/{int(pid_file.read_text())}").exists()


@needs_ffmpeg
async def test_the_whole_run_stops_at_its_budget_and_kills_ffmpeg(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    slow = tmp_path / "ffmpeg"
    slow.write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec sleep 30\n")
    slow.chmod(0o755)
    result = await health.check_ffmpeg(MediaConfig(ffmpeg=str(slow), selfcheck_timeout_s=0.5))
    assert not result.ok
    assert result.detail == "timeout after 0.5s"
    assert result.latency_ms < 5000
    # The process was killed and reaped, not left running.
    assert not still_running(pid_file)


@pytest.fixture
def preflight(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import preflight as module

    yield module
    sys.modules.pop("preflight", None)


def test_preflight_fails_on_failure_and_warns_when_slow(preflight: ModuleType) -> None:
    def result(ok: bool, ms: int) -> health.ServiceCheck:
        return health.ServiceCheck(
            name="ffmpeg", ok=ok, detail="ffmpeg ok · clip 0.4s", latency_ms=ms
        )

    assert preflight.media_check(result(True, 900), slow_s=15).level == "ok"
    slow = preflight.media_check(result(True, 21_000), slow_s=15)
    assert slow.level == "warn"
    assert "slow: 21.0s (above 15s)" in slow.detail
    assert preflight.media_check(result(False, 60_000), slow_s=15).level == "fail"


async def test_encoding_leaves_the_processor_to_the_server(tmp_path: Path) -> None:
    program = tmp_path / "ffmpeg"
    program.write_text(
        f'#!/bin/sh\nsleep 0.2\n"{sys.executable}" -c "import os; print(os.nice(0))"\n'
    )
    program.chmod(0o755)
    tools = probe.MediaTools(MediaConfig(ffmpeg=str(program)))
    film = await tools.ffmpeg("a film")
    sound = await tools.pcm(tmp_path / "a sound", sample_rate=16_000)
    assert int(film) == int(sound) == os.nice(0) + probe.NICENESS
