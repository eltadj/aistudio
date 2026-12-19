"""M3-03: fake video, image and LLM back ends (failures, latency, cost)."""

from __future__ import annotations

import asyncio
import shutil
import time
import wave
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import BaseModel

from studio_core.config import MediaConfig
from studio_core.errors import ContentPolicyViolation, ProviderError, ProviderUnavailable
from studio_core.media.probe import MediaTools
from studio_core.media.synth import png_size, solid_png, tone_wav
from studio_core.providers.base import (
    DurationRange,
    ErrorCode,
    ImageBackend,
    JobState,
    ResolvedVideo,
    VideoBackend,
    is_retryable,
)
from studio_core.providers.fake import (
    FakeFailures,
    FakeImageBackend,
    FakeLLM,
    FakeVideoBackend,
    fake_voice_wav,
)
from studio_core.providers.llm import LLMCall
from studio_core.providers.registry import load_capabilities
from tests.factories import generation_unit as unit
from tests.factories import resolved_refs as refs

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def video(**kwargs: object) -> FakeVideoBackend:
    return CAPS.build("fake.video", **kwargs)  # type: ignore[no-any-return]


# ---------------------------------------------------------------- video
def test_registry_builds_fakes_that_satisfy_the_protocols() -> None:
    v = video()
    assert isinstance(v, FakeVideoBackend) and isinstance(v, VideoBackend)
    i = CAPS.build("fake.image")
    assert isinstance(i, FakeImageBackend) and isinstance(i, ImageBackend)
    assert v.capabilities().backend_id == "fake.video"


def test_builders_are_pure_and_priced() -> None:
    backend = video(cost_usd_per_s=0.16)
    a = backend.build_generate(unit(), refs())
    b = video(cost_usd_per_s=0.16).build_generate(unit(), refs())
    assert a == b and a.estimated_cost_usd == pytest.approx(0.96)
    assert a.body["duration"] == 6 and a.body["ratio"] == "9:16"
    assert [r["tag"] for r in a.body["references"]] == ["@Image1", "@Image2"]
    assert a.body["prompt"].splitlines()[0].startswith("Shot 1, 0-2s: medium_close_up.")
    assert "Mira @Image1" in a.body["prompt"]
    assert video().build_generate(unit(), refs()).estimated_cost_usd == 0.0  # caps price

    source = ResolvedVideo(
        asset_id=uuid4(),
        sha256="a" * 64,
        url="https://cdn.test/v.mp4",
        duration_s=6.0,
        width=720,
        height=1280,
        fps=24,
    )
    edit = backend.build_edit(source, "make the scarf red", refs())
    assert edit.body["operation"] == "edit" and edit.body["source_video"] == source.url
    cont = backend.build_continue(source, unit(), refs())
    assert cont.body["previous_video"] == source.url


NARROW = CAPS.get("fake.video").model_copy(
    update={"duration_s": DurationRange(min=5, max=10), "ratios": ["9:16"]}
)


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda b: b.build_generate(unit(duration_s=12), refs()), "duration 12s out of range"),
        (lambda b: b.build_generate(unit(duration_s=4), refs()), "duration 4s out of range"),
        (lambda b: b.build_generate(unit(aspect="16:9"), refs()), "ratio 16:9 refused"),
        (lambda b: b.build_generate(unit(), refs(images=21)), "20 reference image"),
        (lambda b: b.build_generate(unit(), refs(images=1, videos=6)), "5 reference video"),
    ],
)
def test_builders_refuse_what_the_model_cannot_take(make: object, message: str) -> None:
    with pytest.raises(ProviderError, match=message) as refused:
        make(FakeVideoBackend(NARROW))  # type: ignore[operator]
    assert refused.value.extra["provider_code"] == "invalid" and not is_retryable(refused.value)


async def test_job_lifecycle_and_cost() -> None:
    backend = video(polls_until_done=3, cost_usd_per_s=0.1, cost_factor=1.5)
    handle = await backend.submit(backend.build_generate(unit(), refs()))
    states = [(await backend.poll(handle)).state for _ in range(4)]
    assert states == [JobState.QUEUED, JobState.RUNNING, JobState.COMPLETED, JobState.COMPLETED]
    assert backend.cost_of(handle) == pytest.approx(0.9)  # 6 s x 0.1 x 1.5
    assert len(backend.submitted) == 1


@needs_ffmpeg
async def test_download_matches_the_request(tmp_path: Path) -> None:
    backend = video(cache_dir=tmp_path / "cache")
    handle = await backend.submit(backend.build_generate(unit(duration_s=4, aspect="16:9"), refs()))
    with pytest.raises(ProviderError, match="not completed"):
        await backend.download(handle, tmp_path / "early.mp4")
    await backend.poll(handle)
    out = await backend.download(handle, tmp_path / "out" / "take.mp4")
    info = await MediaTools(MediaConfig()).probe(out)
    assert (info.width, info.height) == (1280, 720)
    assert info.duration_ms is not None and abs(info.duration_ms - 4000) < 150
    assert info.fps == 24 and info.has_audio
    # A second download of the same request comes from the cache.
    again = await backend.download(handle, tmp_path / "again.mp4")
    assert again.read_bytes() == out.read_bytes()
    assert len(list((tmp_path / "cache").glob("*.mp4"))) == 1


async def test_scripted_failures_at_poll() -> None:
    failures = FakeFailures(
        script=[ErrorCode.CONTENT_POLICY, None, ErrorCode.OVERLOADED], retryable=True
    )
    backend = video(failures=failures)
    request = backend.build_generate(unit(), refs())
    handles = [await backend.submit(request) for _ in range(3)]
    statuses = [await backend.poll(h) for h in handles]
    assert [s.state for s in statuses] == [JobState.FAILED, JobState.COMPLETED, JobState.FAILED]
    assert not statuses[0].retryable  # a content-policy refusal is never retried as is
    with pytest.raises(ContentPolicyViolation):
        statuses[0].raise_for_failure()
    with pytest.raises(ProviderUnavailable) as overloaded:
        statuses[2].raise_for_failure()
    assert is_retryable(overloaded.value)
    assert backend.cost_of(handles[0]) == 0.0


async def test_failures_at_submit_and_fail_rate() -> None:
    backend = video(
        failures=FakeFailures(fail_rate=1.0, error_code=ErrorCode.RATE_LIMITED), fail_at="submit"
    )
    with pytest.raises(ProviderError) as refused:
        await backend.submit(backend.build_generate(unit(), refs()))
    assert refused.value.code == "rate_limited" and is_retryable(refused.value)
    assert backend.jobs == {}

    def outcomes(seed: int) -> list[ErrorCode | None]:
        f = FakeFailures(fail_rate=0.5, seed=seed)
        return [f.draw() for _ in range(40)]

    assert outcomes(7) == outcomes(7)  # reproducible
    failed = sum(o is not None for o in outcomes(7))
    assert 10 < failed < 30
    with pytest.raises(ValueError):
        FakeFailures(fail_rate=1.5)


async def test_latency_is_applied() -> None:
    backend = video(latency_s=0.05)
    start = time.perf_counter()
    await asyncio.gather(
        *(backend.submit(backend.build_generate(unit(), refs())) for _ in range(3))
    )
    elapsed = time.perf_counter() - start
    assert 0.05 <= elapsed < 0.5  # concurrent calls overlap


# ---------------------------------------------------------------- image
async def test_image_generate_and_edit(tmp_path: Path) -> None:
    backend = CAPS.build("fake.image", out_dir=tmp_path, cost_usd_per_image=0.04)
    paths = await backend.generate("Mira turnaround", refs(images=3), 3, "720x1280")
    assert len(paths) == 3 and len({p.read_bytes() for p in paths}) == 3
    assert all(png_size(p.read_bytes()) == (720, 1280) for p in paths)
    assert backend.spent_usd == pytest.approx(0.12) and backend.estimate(2) == pytest.approx(0.08)

    edited = await backend.edit(paths[0], "add a bandage on the left hand", refs(images=1))
    assert png_size(edited[0].read_bytes()) == (720, 1280)
    assert [c["kind"] for c in backend.calls] == ["generate", "edit"]


@pytest.mark.parametrize(
    ("n", "size", "images", "message"),
    [
        (1, "1000x1000", 0, "multiples of 16"),
        (1, "256x256", 0, "pixels"),
        (11, "1024x1024", 0, "11 outputs"),
        (1, "1024x1024", 11, "10 reference image"),
        (1, "big", 0, "WIDTHxHEIGHT"),
    ],
)
async def test_image_requests_are_checked(n: int, size: str, images: int, message: str) -> None:
    backend = CAPS.build("fake.image")
    with pytest.raises(ProviderError, match=message):
        await backend.generate("x", refs(images=images), n, size)
    assert backend.calls == []  # refused before the "network"


async def test_image_failures() -> None:
    backend = CAPS.build("fake.image", failures=FakeFailures(script=[ErrorCode.CONTENT_POLICY]))
    with pytest.raises(ContentPolicyViolation):
        await backend.generate("a famous mouse", refs(images=0), 1, "1024x1024")
    assert len(await backend.generate("Mira", refs(images=0), 1, "1024x1024")) == 1


# ---------------------------------------------------------------- LLM
class Verdict(BaseModel):
    ok: bool


def call(purpose: str = "qc.check") -> LLMCall:
    return LLMCall(
        purpose=purpose, model="test-model", system="s", prompt="Is Mira on screen? " * 20
    )


async def test_fake_llm_cost_latency_and_failures() -> None:
    llm = FakeLLM(
        default={"ok": True},
        latency_s=0.02,
        failures=FakeFailures(script=[ErrorCode.RATE_LIMITED, None]),
        usd_per_1k_tokens=0.5,
    )
    with pytest.raises(ProviderError) as limited:
        await llm.structured(call(), Verdict)
    assert limited.value.code == "rate_limited"
    start = time.perf_counter()
    result = await llm.structured(call(), Verdict)
    assert time.perf_counter() - start >= 0.02
    assert result.output.ok
    tokens = result.usage.input_tokens + result.usage.output_tokens
    assert (
        result.cost_usd == pytest.approx(tokens / 1000 * 0.5) and llm.spent_usd == result.cost_usd
    )
    assert len(llm.calls) == 2

    with pytest.raises(ProviderError, match="no scripted answer"):
        await FakeLLM().structured(call(), Verdict)


# ---------------------------------------------------------------- synthetic media
def test_synthetic_media() -> None:
    png = solid_png(32, 16, (255, 0, 0))
    assert png_size(png) == (32, 16) and png_size(b"not a png") is None
    with pytest.raises(ValueError):
        solid_png(0, 1, (0, 0, 0))
    with wave.open(BytesIO(tone_wav(0.5)), "rb") as w:
        assert (w.getnchannels(), w.getframerate(), w.getnframes()) == (1, 48000, 24000)
    with wave.open(BytesIO(fake_voice_wav("That's the sock!" * 3)), "rb") as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(48 / 15, abs=0.01)
