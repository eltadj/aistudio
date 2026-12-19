"""M3-04: what is specific to the Meta Model API route of Muse Video 2.

The behaviour both routes share (bodies, refusals, errors, polling, downloads) is in
test_video_contract.py, parametrised over the Meta and fal back ends."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from studio_core.config import MediaConfig
from studio_core.errors import ProviderError
from studio_core.ir.lab import Region
from studio_core.media.probe import MediaTools
from studio_core.providers.base import ErrorCode, JobHandle, JobState
from studio_core.providers.meta_muse_video import (
    MetaMuseVideoBackend,
    check_prompt_tags,
    normalize_input_video,
    region_hint,
    safety_identifier_for,
)
from studio_core.providers.registry import load_capabilities
from tests.factories import resolve, spec
from tests.vcr_replay import Recorder

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def backend(**kwargs: Any) -> MetaMuseVideoBackend:
    kwargs.setdefault("api_key", "test-key-not-a-secret")
    return CAPS.build("meta.muse-video-2", **kwargs)  # type: ignore[no-any-return]


def test_safety_identifier_is_stable_and_never_the_address() -> None:
    ident = safety_identifier_for("Someone@Example.com ")
    assert ident == safety_identifier_for("someone@example.com") and "@" not in ident
    assert len(ident) == 32
    s = spec(backend_id="meta.muse-video-2")
    body = backend(safety_identifier=ident).build(s, resolve(s)).body
    assert body["safety_identifier"] == ident
    assert "safety_identifier" not in backend().build(s, resolve(s)).body


def test_check_prompt_tags_counts_each_array() -> None:
    check_prompt_tags(
        {"prompt": "@Image1 @Video1", "reference_images": [{}], "reference_videos": [{}]}
    )
    with pytest.raises(ProviderError, match="@Video2 has no media"):
        check_prompt_tags({"prompt": "@Video2", "reference_videos": [{}]})


def test_region_hint() -> None:
    assert region_hint(None) == ""
    assert region_hint(Region(t_start_ms=0, t_end_ms=1000)) == (
        "Change only 0-1s. Keep everything else identical."
    )


async def test_an_expired_job_is_not_retried() -> None:
    job = JobHandle(
        backend_id="meta.muse-video-2", provider_job_id="vid_8f2c41", submitted_at=datetime.now(UTC)
    )
    with Recorder("meta_muse_video").cassette("poll_expired"):
        status = await backend().poll(job)
    assert status.state is JobState.FAILED
    assert status.error_code is ErrorCode.UNKNOWN and status.retryable is False


@needs_ffmpeg
async def test_normalize_input_video(tmp_path: Path) -> None:
    media = MediaTools(MediaConfig())
    raw = await media.color_clip(
        tmp_path / "phone.mp4", width=1080, height=1920, duration_s=4.2, fps=30, rgb=(200, 40, 40)
    )
    out = await normalize_input_video(media, raw, tmp_path / "ok.mp4", ratio="9:16")
    info = await media.probe(out)
    assert (info.width, info.height, info.fps) == (720, 1280, 24)
    assert info.duration_ms is not None and abs(info.duration_ms - 4200) < 100
