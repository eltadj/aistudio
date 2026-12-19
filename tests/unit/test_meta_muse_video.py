"""M3-04: Muse Video 2 through the Meta Model API, built from a GenerationSpec.

Request bodies are snapshot-tested for the three operators; statuses and errors are replayed
from hand-written cassettes (record_mode=none: no request ever reaches the network)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import vcr

from studio_core.config import MediaConfig
from studio_core.errors import (
    ConfigError,
    ContentPolicyViolation,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)
from studio_core.ir.lab import Region
from studio_core.media.probe import MediaTools
from studio_core.providers.base import (
    ErrorCode,
    JobHandle,
    JobState,
    ProviderRequest,
    VideoBackend,
    is_retryable,
)
from studio_core.providers.meta_muse_video import (
    MetaMuseVideoBackend,
    check_prompt_tags,
    normalize_input_video,
    region_hint,
    safety_identifier_for,
)
from studio_core.providers.registry import load_capabilities
from tests.factories import ref_item, resolve, source_video, spec
from tests.snapshots import assert_snapshot

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
CASSETTES = Path(__file__).resolve().parents[1] / "cassettes" / "meta_muse_video"
JOB = "vid_8f2c41"
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def backend(**kwargs: Any) -> MetaMuseVideoBackend:
    kwargs.setdefault("api_key", "test-key-not-a-secret")
    return CAPS.build("meta.muse-video-2", **kwargs)  # type: ignore[no-any-return]


def muse_spec(**kwargs: Any):  # type: ignore[no-untyped-def]
    return spec(backend_id="meta.muse-video-2", **kwargs)


class Recorder:
    """vcrpy configured to replay only, capturing what the adapter actually sent.

    vcrpy also passes the cassette's own requests through the hook when it loads a file;
    those have no headers, live ones carry the adapter's user agent."""

    def __init__(self) -> None:
        self.sent: list[Any] = []
        self.vcr = vcr.VCR(
            cassette_library_dir=str(CASSETTES),
            record_mode="none",
            match_on=["method", "path"],
            filter_headers=["authorization"],
            before_record_request=self._capture,
        )

    def _capture(self, request: Any) -> Any:
        if request.headers:  # a live request, not one loaded from the cassette
            self.sent.append(request)
        return request

    def cassette(self, name: str) -> Any:
        return self.vcr.use_cassette(f"{name}.yaml", allow_playback_repeats=False)


def handle() -> JobHandle:
    from datetime import UTC, datetime

    return JobHandle(
        backend_id="meta.muse-video-2", provider_job_id=JOB, submitted_at=datetime.now(UTC)
    )


# ---------------------------------------------------------------- construction
def test_needs_a_key_and_satisfies_the_protocol() -> None:
    with pytest.raises(ConfigError, match="META_MODEL_API_KEY"):
        backend(api_key=None)
    assert isinstance(backend(), VideoBackend)
    ident = safety_identifier_for("Someone@Example.com ")
    assert ident == safety_identifier_for("someone@example.com") and "@" not in ident
    assert len(ident) == 32


# ---------------------------------------------------------------- pure builder
def test_generate_body_snapshot() -> None:
    s = muse_spec(
        prompt=(
            "Shot 1, 0-2s: medium close-up, slow push-in.\nMira @Image1 raises the red scarf. "
            'Gus @Image2 watches.\nMira, whispered, voice @Audio1: "That\'s the sock!"'
        ),
        images=2,
        audios=1,
        params={"duration": 6, "ratio": "9:16"},
    )
    request = backend(safety_identifier=safety_identifier_for("founder")).build(s, resolve(s))
    assert request.estimated_cost_usd == pytest.approx(0.96)  # 6 s x 0.16
    assert [i["image_url"] for i in request.body["reference_images"]] == [
        f"https://cdn.test/{r.item.asset_id}" for r in s.references[:2]
    ]
    assert "previous_video" not in request.body and "reference_videos" not in request.body
    assert_snapshot("meta_muse_video/generate", request.model_dump(mode="json"))


def test_edit_body_snapshot_shifts_video_tags_and_words_the_region() -> None:
    s = muse_spec(
        operator="edit",
        source=True,
        prompt="",
        instruction="Make the scarf red and match the motion of @Video1.",
        images=1,
        videos=1,
        region=Region(box=(0.25, 0.5, 0.5, 0.25), t_start_ms=2000, t_end_ms=3500),
    )
    request = backend().build(s, resolve(s))
    body = request.body
    assert body["reference_videos"][0] == {"video_url": "https://cdn.test/source.mp4"}
    assert body["prompt"].startswith(
        "Edit @Video1. Make the scarf red and match the motion of @Video2."
    )
    assert "25% from the left and 50% from the top, 50% wide and 25% high" in body["prompt"]
    assert "Change only 2-3.5s." in body["prompt"]
    assert (body["duration"], body["ratio"]) == (6, "9:16")  # those of the source
    assert_snapshot("meta_muse_video/edit", request.model_dump(mode="json"))


def test_continue_body_snapshot() -> None:
    s = muse_spec(
        operator="continue",
        source=True,
        prompt="Gus @Image1 rolls out of frame, the neon flickers.",
        images=1,
        params={"duration": 5},
    )
    request = backend().build(s, resolve(s, source=source_video(width=1280, height=720)))
    assert request.body["previous_video"] == {"video_url": "https://cdn.test/source.mp4"}
    assert (request.body["duration"], request.body["ratio"]) == (5, "16:9")
    assert request.estimated_cost_usd == pytest.approx(0.8)
    assert_snapshot("meta_muse_video/continue", request.model_dump(mode="json"))


@pytest.mark.parametrize(
    ("kwargs", "source", "message"),
    [
        ({"prompt": "Mira @Image3 waves."}, None, "@Image3 has no media"),
        ({"prompt": "@Audio1 hums.", "images": 0}, None, "@Audio1 has no media"),
        ({"images": 21}, None, "20 reference image"),
        ({"params": {"duration": 31, "ratio": "9:16"}}, None, "duration 31s"),
        ({"params": {"duration": 6, "ratio": "2:1"}}, None, "ratio 2:1"),
        ({"n_outputs": 2}, None, "2 outputs"),
        (
            {"operator": "edit", "source": True, "instruction": "x", "videos": 5, "prompt": ""},
            None,
            "5 reference video",  # the source clip takes one of the five slots
        ),
        (
            {"operator": "edit", "source": True, "instruction": "x", "prompt": ""},
            source_video(width=1080, height=1920),
            "not an output size",
        ),
        (
            {"operator": "continue", "source": True, "params": {"duration": 6}},
            source_video().model_copy(update={"fps": 30.0}),
            "30.0 fps, needs 24",
        ),
        (
            {"operator": "continue", "source": True, "params": {"duration": 6}},
            source_video(duration_s=2.5),
            "lasts 2.5s",
        ),
        (
            {
                "operator": "edit",
                "source": True,
                "instruction": "x",
                "prompt": "",
                "region": Region(mask_asset_id=ref_item("image", 9).asset_id),
            },
            None,
            "mask edits not supported",
        ),
    ],
)
def test_build_refuses_before_sending(kwargs: dict[str, Any], source: Any, message: str) -> None:
    s = muse_spec(**kwargs)
    with pytest.raises(ProviderError, match=message) as refused:
        backend().build(s, resolve(s, source=source))
    assert refused.value.extra["provider_code"] == "invalid" and not is_retryable(refused.value)


def test_region_hint() -> None:
    assert region_hint(None) == ""
    assert region_hint(Region(t_start_ms=0, t_end_ms=1000)) == (
        "Change only 0-1s. Keep everything else identical."
    )


# ---------------------------------------------------------------- network (cassettes)
async def test_submit_sends_the_exact_body() -> None:
    rec = Recorder()
    s = muse_spec()
    adapter = backend()
    request = adapter.build(s, resolve(s))
    with rec.cassette("submit_ok") as cassette:
        submitted = await adapter.submit(request)
    assert cassette.all_played
    assert submitted.provider_job_id == JOB and submitted.backend_id == "meta.muse-video-2"
    assert json.loads(rec.sent[0].body) == request.body  # nothing added, nothing dropped


async def test_a_tag_without_media_is_never_sent() -> None:
    body = {"model": "muse-video-2.0", "prompt": "Mira @Image2", "reference_images": [{}]}
    forged = ProviderRequest.of("meta.muse-video-2", body, 0.96)
    with pytest.raises(ProviderError, match="@Image2 has no media"):
        check_prompt_tags(forged.body)
    rec = Recorder()
    with rec.cassette("no_request"), pytest.raises(ProviderError, match="@Image2 has no media"):
        await backend().submit(forged)
    assert rec.sent == []


@pytest.mark.parametrize(
    ("cassette", "exception", "code", "retryable"),
    [
        ("submit_content_policy", ContentPolicyViolation, "content_policy", False),
        ("submit_rate_limited", RateLimited, "rate_limited", True),
        ("submit_overloaded", ProviderUnavailable, "overloaded", True),
    ],
)
async def test_submit_errors_are_normalised(
    cassette: str, exception: type[Exception], code: str, retryable: bool
) -> None:
    s = muse_spec()
    adapter = backend()
    with Recorder().cassette(cassette), pytest.raises(exception) as raised:
        await adapter.submit(adapter.build(s, resolve(s)))
    assert raised.value.extra["provider_code"] == code  # type: ignore[attr-defined]
    assert is_retryable(raised.value) is retryable
    if cassette == "submit_rate_limited":
        assert raised.value.extra["retry_after"] == "20"  # type: ignore[attr-defined]


async def test_poll_lifecycle() -> None:
    with Recorder().cassette("poll_lifecycle") as cassette:
        states = [(await backend().poll(handle())).state for _ in range(3)]
    assert states == [JobState.QUEUED, JobState.RUNNING, JobState.COMPLETED]
    assert cassette.all_played


@pytest.mark.parametrize(
    ("cassette", "code", "retryable", "exception"),
    [
        ("poll_failed_retryable", ErrorCode.OVERLOADED, True, ProviderUnavailable),
        # A content-policy refusal is never retried as is, whatever the provider says.
        ("poll_failed_policy", ErrorCode.CONTENT_POLICY, False, ContentPolicyViolation),
        ("poll_expired", ErrorCode.UNKNOWN, False, ProviderError),
    ],
)
async def test_poll_failures(
    cassette: str, code: ErrorCode, retryable: bool, exception: type[Exception]
) -> None:
    with Recorder().cassette(cassette):
        status = await backend().poll(handle())
    assert status.state is JobState.FAILED and status.done
    assert status.error_code is code and status.retryable is retryable
    with pytest.raises(exception):
        status.raise_for_failure()


async def test_download_copies_the_file(tmp_path: Path) -> None:
    dest = tmp_path / "takes" / "take.mp4"
    with Recorder().cassette("download_ok"):
        out = await backend().download(handle(), dest)
    assert out == dest and dest.read_bytes().startswith(b"fake-mp4-bytes")
    assert list(dest.parent.iterdir()) == [dest]  # no partial file left behind


async def test_download_of_an_expired_video(tmp_path: Path) -> None:
    dest = tmp_path / "take.mp4"
    with Recorder().cassette("download_expired"), pytest.raises(ProviderError) as raised:
        await backend().download(handle(), dest)
    assert raised.value.extra["http_status"] == 404 and not is_retryable(raised.value)
    assert not dest.exists() and not (tmp_path / ".take.mp4.part").exists()


# ---------------------------------------------------------------- input normalisation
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
