"""M3-03, M3-07 and M3-09: fake video, image, audio and LLM back ends (failures, latency,
cost) and the fingerprint of their outputs (docs/plan.md, section 19)."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
import wave
from io import BytesIO
from pathlib import Path

import pytest
from pydantic import BaseModel

from studio_core.assets.embeddings import FingerprintEmbedder
from studio_core.config import MediaConfig
from studio_core.errors import ContentPolicyViolation, ProviderError, ProviderUnavailable
from studio_core.ir.lab import Region
from studio_core.media.fingerprint import (
    TEXT_KEY,
    Fingerprint,
    colour_close,
    decode_png,
    fingerprint_colour,
    fingerprint_frequency,
    png_text,
    read_fingerprint,
    tone_frequency,
)
from studio_core.media.probe import MediaTools
from studio_core.media.synth import png_size, solid_png, tone_wav, voice_of
from studio_core.providers.base import (
    AudioBackend,
    DurationRange,
    ErrorCode,
    ImageBackend,
    JobState,
    ResolvedImage,
    VideoBackend,
    is_retryable,
    spec_hash,
)
from studio_core.providers.fake import (
    FakeAudioBackend,
    FakeFailures,
    FakeImageBackend,
    FakeLLM,
    FakeStills,
    FakeVideoBackend,
    fake_voice_wav,
)
from studio_core.providers.llm import LLMCall
from studio_core.providers.registry import load_capabilities
from tests.factories import asset_uuid, ref_item, resolve, source_image, source_video, spec

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def video(**kwargs: object) -> FakeVideoBackend:
    return CAPS.build("fake.video", **kwargs)  # type: ignore[no-any-return]


def image(**kwargs: object) -> FakeImageBackend:
    return CAPS.build("fake.image", **kwargs)  # type: ignore[no-any-return]


def built(backend: FakeVideoBackend, **kwargs: object):  # type: ignore[no-untyped-def]
    s = spec(**kwargs)  # type: ignore[arg-type]
    return backend.build(s, resolve(s))


# ---------------------------------------------------------------- video
def test_registry_builds_fakes_that_satisfy_the_protocols() -> None:
    v = video()
    assert isinstance(v, FakeVideoBackend) and isinstance(v, VideoBackend)
    i = image()
    assert isinstance(i, FakeImageBackend) and isinstance(i, ImageBackend)
    assert v.capabilities().backend_id == "fake.video"


def test_build_is_pure_and_priced() -> None:
    backend = video(cost_usd_per_s=0.16)
    a = built(backend)
    b = built(video(cost_usd_per_s=0.16))
    assert a == b and a.estimated_cost_usd == pytest.approx(0.96)
    assert a.body["duration"] == 6 and a.body["ratio"] == "9:16"
    assert a.body["operation"] == "generate"
    assert [r["tag"] for r in a.body["references"]] == ["@Image1", "@Image2"]
    assert a.body["prompt"].startswith("Mira @Image1 raises")
    assert a.body["spec_hash"] == spec_hash(spec())
    assert built(video()).estimated_cost_usd == 0.0  # capability price

    # An edit keeps the source's length and frame; a continuation defaults to its frame.
    edit = built(backend, operator="edit", source=True, prompt="", instruction="make it red")
    assert edit.body["operation"] == "edit" and edit.body["source"]["url"].endswith("source.mp4")
    assert (edit.body["duration"], edit.body["ratio"]) == (6, "9:16")
    s = spec(operator="continue", source=True, params={"duration": 4})
    cont = backend.build(s, resolve(s, source=source_video(width=1280, height=720)))
    assert (cont.body["duration"], cont.body["ratio"]) == (4, "16:9")


NARROW = CAPS.get("fake.video").model_copy(
    update={
        "duration_s": DurationRange(min=5, max=10),
        "ratios": ["9:16"],
        "supports": CAPS.get("fake.video").supports.model_copy(update={"continue_": False}),
    }
)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"params": {"duration": 12, "ratio": "9:16"}}, "duration 12s out of range"),
        ({"params": {"duration": 4, "ratio": "9:16"}}, "duration 4s out of range"),
        ({"params": {"duration": 6, "ratio": "16:9"}}, "ratio 16:9 refused"),
        ({"params": {"ratio": "9:16"}}, "params.duration"),
        ({"params": {"duration": 6}}, "params.ratio"),
        ({"images": 21}, "20 reference image"),
        ({"images": 1, "videos": 6, "prompt": "x"}, "5 reference video"),
        ({"prompt": "Mira @Image3 waves."}, "@Image3 has no media"),
        ({"prompt": "Gus @Video1 rolls."}, "@Video1 has no media"),
        ({"operator": "continue", "source": True}, "operator continue not supported"),
        ({"backend_id": "fake.other"}, "spec is for fake.other"),
        ({"n_outputs": 2}, "2 outputs"),
    ],
)
def test_build_refuses_what_the_model_cannot_take(kwargs: dict[str, object], message: str) -> None:
    s = spec(**kwargs)  # type: ignore[arg-type]
    with pytest.raises(ProviderError, match=message) as refused:
        FakeVideoBackend(NARROW).build(s, resolve(s))
    assert refused.value.extra["provider_code"] == "invalid" and not is_retryable(refused.value)


def test_build_refuses_references_that_do_not_match_the_spec() -> None:
    backend = video()
    s = spec()
    other = spec(references=[ref_item("image", 0), ref_item("image", 5)])
    with pytest.raises(ProviderError, match="differ from the spec"):
        backend.build(s, resolve(other))
    with pytest.raises(ProviderError, match="not resolved"):
        backend.build(spec(operator="edit", source=True, instruction="x"), resolve(s))
    edit = spec(operator="edit", source=True, instruction="x")
    with pytest.raises(ProviderError, match="needs a video source"):
        backend.build(edit, resolve(edit, source=source_image()))
    with pytest.raises(ProviderError, match="not an output size"):
        backend.build(edit, resolve(edit, source=source_video(width=700, height=1280)))
    mask = Region(mask_asset_id=s.references[0].item.asset_id)
    masked = spec(operator="edit", source=True, instruction="x", region=mask)
    with pytest.raises(ProviderError, match="mask edits not supported"):
        backend.build(masked, resolve(masked))


async def test_job_lifecycle_and_cost() -> None:
    backend = video(polls_until_done=3, cost_usd_per_s=0.1, cost_factor=1.5)
    handle = await backend.submit(built(backend))
    states = [(await backend.poll(handle)).state for _ in range(4)]
    assert states == [JobState.QUEUED, JobState.RUNNING, JobState.COMPLETED, JobState.COMPLETED]
    assert backend.cost_of(handle) == pytest.approx(0.9)  # 6 s x 0.1 x 1.5
    assert len(backend.submitted) == 1


def _run(*argv: str) -> bytes:
    return subprocess.run(argv, check=True, capture_output=True).stdout


def video_fingerprint(path: Path, at_s: float, width: int, height: int) -> Fingerprint:
    """The fingerprint of one decoded frame (raw rgb24) of a video."""
    raw = _run(
        "ffmpeg", "-v", "error", "-ss", str(at_s), "-i", str(path), "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    )  # fmt: skip

    def pixel(x: int, y: int) -> tuple[int, int, int]:
        i = (y * width + x) * 3
        return raw[i], raw[i + 1], raw[i + 2]

    return read_fingerprint(width, height, pixel)


def video_comment(path: Path) -> dict[str, object]:
    out = _run(
        "ffprobe", "-v", "error", "-show_entries", "format_tags=comment", "-of", "json", str(path)
    )
    return json.loads(json.loads(out)["format"]["tags"]["comment"])  # type: ignore[no-any-return]


@needs_ffmpeg
async def test_download_matches_the_spec_and_carries_the_fingerprint(tmp_path: Path) -> None:
    backend = video(cache_dir=tmp_path / "cache")
    s = spec(params={"duration": 4, "ratio": "16:9"})
    request = backend.build(s, resolve(s))
    handle = await backend.submit(request)
    with pytest.raises(ProviderError, match="not completed"):
        await backend.download(handle, tmp_path / "early.mp4")
    await backend.poll(handle)
    out = await backend.download(handle, tmp_path / "out" / "take.mp4")
    info = await MediaTools(MediaConfig()).probe(out)
    assert (info.width, info.height) == (1280, 720)
    assert info.duration_ms is not None and abs(info.duration_ms - 4000) < 150
    assert info.fps == 24 and info.has_audio

    seen = await asyncio.to_thread(video_fingerprint, out, 1.0, 1280, 720)
    expected = fingerprint_colour(s.prompt, s.references[0].item.sha256, 0)
    assert colour_close(seen.colour, expected), (seen.colour, expected)
    assert seen.valid and seen.index == 0 and seen.hash_prefix == spec_hash(s)[:4]
    comment = await asyncio.to_thread(video_comment, out)
    assert comment["references"] == [r.item.sha256 for r in s.references]

    # A second download of the same request comes from the cache.
    again = await backend.download(handle, tmp_path / "again.mp4")
    assert again.read_bytes() == out.read_bytes()
    assert len(list((tmp_path / "cache").glob("*.mp4"))) == 1


@needs_ffmpeg
async def test_a_still_of_a_fake_clip_is_of_whoever_the_clip_is(tmp_path: Path) -> None:
    backend = video(cache_dir=tmp_path / "cache")
    s = spec(params={"duration": 4, "ratio": "9:16"})
    handle = await backend.submit(backend.build(s, resolve(s)))
    await backend.poll(handle)
    clip = await backend.download(handle, tmp_path / "clip.mp4")
    still = await FakeStills(MediaConfig()).frame(clip, tmp_path / "still.png", at_s=1.0)
    data = await asyncio.to_thread(still.read_bytes)
    assert png_size(data) == (720, 1280)
    assert FingerprintEmbedder.identity(data) == s.references[0].item.sha256


async def test_scripted_failures_at_poll() -> None:
    failures = FakeFailures(
        script=[ErrorCode.CONTENT_POLICY, None, ErrorCode.OVERLOADED], retryable=True
    )
    backend = video(failures=failures)
    request = built(backend)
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
        await backend.submit(built(backend))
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
    await asyncio.gather(*(backend.submit(built(backend)) for _ in range(3)))
    elapsed = time.perf_counter() - start
    assert 0.05 <= elapsed < 0.5  # concurrent calls overlap


# ---------------------------------------------------------------- image
def image_spec(**kwargs: object):  # type: ignore[no-untyped-def]
    return spec(media="image", **kwargs)  # type: ignore[arg-type]


async def test_image_generate_edit_and_variation(tmp_path: Path) -> None:
    backend = image(cost_usd_per_image=0.04)
    s = image_spec(n_outputs=3)
    request = backend.build(s, resolve(s))
    assert request.estimated_cost_usd == pytest.approx(0.12) and request.body["n"] == 3
    paths = await backend.run(request, tmp_path / "gen")
    assert len(paths) == 3 and len({p.read_bytes() for p in paths}) == 3
    assert all(png_size(p.read_bytes()) == (720, 1280) for p in paths)
    assert backend.spent_usd == pytest.approx(0.12)
    # Same request, same bytes: outputs are deterministic.
    again = await backend.run(request, tmp_path / "again")
    assert [p.read_bytes() for p in again] == [p.read_bytes() for p in paths]

    edit = image_spec(
        operator="edit",
        source=True,
        prompt="",
        instruction="add a bandage on the left hand",
        images=1,
        params={},
        region=Region(box=(0.1, 0.5, 0.3, 0.2)),
    )
    req = backend.build(edit, resolve(edit, source=source_image(832, 1216)))
    assert req.body["size"] == "832x1216" and req.body["region"]["box"] == [0.1, 0.5, 0.3, 0.2]
    edited = await backend.run(req, tmp_path / "edit")
    assert png_size(edited[0].read_bytes()) == (832, 1216)

    variation = image_spec(operator="variation", source=True, images=0, prompt="", n_outputs=2)
    assert len(await backend.run(backend.build(variation, resolve(variation)), tmp_path)) == 2
    operations = [c.body["operation"] for c in backend.calls]
    assert operations == ["generate", "generate", "edit", "variation"]


def test_image_mask_edit_needs_the_resolved_mask() -> None:
    backend = image()  # fake.image declares mask_edit
    mask_id = asset_uuid("mask", 0)
    s = image_spec(
        operator="edit", source=True, prompt="", instruction="pointier ears",
        region=Region(mask_asset_id=mask_id),
    )  # fmt: skip
    mask = ResolvedImage(asset_id=mask_id, sha256="f" * 64, url="https://cdn.test/m.png",
                         width=720, height=1280)  # fmt: skip
    assert backend.build(s, resolve(s, mask=mask)).body["mask"] == "https://cdn.test/m.png"
    with pytest.raises(ProviderError, match=r"mask .* is not resolved"):
        backend.build(s, resolve(s))
    plain = image_spec()
    with pytest.raises(ProviderError, match="without a region mask"):
        backend.build(plain, resolve(plain, mask=mask))


async def test_image_outputs_carry_the_fingerprint(tmp_path: Path) -> None:
    backend = image()
    s = image_spec(n_outputs=2)
    paths = await backend.run(backend.build(s, resolve(s)), tmp_path)
    for index, path in enumerate(paths):
        data = path.read_bytes()
        seen = read_fingerprint(*decode_png(data))
        assert seen.colour == fingerprint_colour(s.prompt, s.references[0].item.sha256, index)
        assert seen.valid and seen.index == index and seen.hash_prefix == spec_hash(s)[:4]
        meta = json.loads(png_text(data)[TEXT_KEY])
        assert meta == {
            "spec_hash": spec_hash(s),
            "index": index,
            "references": [r.item.sha256 for r in s.references],
            "roles": [str(r.item.role) for r in s.references],
        }

    # The colour changes when the first reference changes (and only the reference).
    swapped = image_spec(references=[ref_item("image", 7), ref_item("image", 1)])
    other = await backend.run(backend.build(swapped, resolve(swapped)), tmp_path / "b")
    first = read_fingerprint(*decode_png(paths[0].read_bytes())).colour
    assert read_fingerprint(*decode_png(other[0].read_bytes())).colour != first
    later = image_spec(references=[ref_item("image", 0), ref_item("image", 7)])
    same = await backend.run(backend.build(later, resolve(later)), tmp_path / "c")
    assert read_fingerprint(*decode_png(same[0].read_bytes())).colour == first


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"params": {"size": "1000x1000"}}, "multiples of 16"),
        ({"params": {"size": "256x256"}}, "pixels"),
        ({"params": {}}, "params.size"),
        ({"n_outputs": 11}, "less than or equal to 10"),
        ({"images": 11}, "10 reference image"),
        ({"params": {"size": "big"}}, "WIDTHxHEIGHT"),
        ({"operator": "upscale", "source": True, "prompt": ""}, "upscale not supported"),
    ],
)
def test_image_specs_are_checked(kwargs: dict[str, object], message: str) -> None:
    backend = image()
    with pytest.raises((ProviderError, ValueError), match=message):
        s = image_spec(**kwargs)
        backend.build(s, resolve(s))
    assert backend.calls == []  # refused before the "network"


async def test_image_failures(tmp_path: Path) -> None:
    backend = image(failures=FakeFailures(script=[ErrorCode.CONTENT_POLICY]))
    request = backend.build(image_spec(), resolve(image_spec()))
    with pytest.raises(ContentPolicyViolation):
        await backend.run(request, tmp_path)
    assert len(await backend.run(request, tmp_path)) == 1
    assert backend.spent_usd == 0.0


# ---------------------------------------------------------------- audio
LINE = "That's the sock! I told you it was the sock, Gus."


def audio(**kwargs: object) -> FakeAudioBackend:
    return CAPS.build("fake.audio", **kwargs)  # type: ignore[no-any-return]


def audio_spec(operator: str = "tts", **kwargs: object):  # type: ignore[no-untyped-def]
    kwargs.setdefault("images", 0)
    kwargs.setdefault("prompt", LINE)
    kwargs.setdefault("params", {"voice_id": "fakevoice01"} if operator == "tts" else {})
    return spec(media="audio", operator=operator, backend_id="fake.audio", **kwargs)  # type: ignore[arg-type]


def wav_seconds(data: bytes) -> float:
    with wave.open(BytesIO(data), "rb") as w:
        assert w.getframerate() == 24000
        return w.getnframes() / w.getframerate()


async def test_audio_tts_makes_one_fingerprinted_wav(tmp_path: Path) -> None:
    backend = audio()
    assert isinstance(backend, AudioBackend)
    s = audio_spec(prompt=LINE)
    request = backend.build(s, resolve(s))
    (path,) = await backend.run(request, tmp_path)
    data = path.read_bytes()
    assert path.suffix == ".wav" and path.name.startswith(request.request_hash[:16])
    assert wav_seconds(data) == pytest.approx(len(LINE) / 15, abs=0.01)
    tone = fingerprint_frequency(f"fakevoice01: {LINE}", 0)  # a voice, a line: a tone
    assert tone_frequency(data) == pytest.approx(tone, abs=2)
    voice = voice_of(data)
    assert voice is not None
    assert voice["provider"] == "fake" and voice["voice_id"] == "fakevoice01"
    assert voice[TEXT_KEY] == {"spec_hash": spec_hash(s), "index": 0, "references": []}
    # Same request, same bytes.
    assert (await backend.run(request, tmp_path / "again"))[0].read_bytes() == data


async def test_audio_voice_design_returns_n_distinct_previews(tmp_path: Path) -> None:
    backend = audio()
    s = audio_spec(
        "voice_design",
        prompt="A small, raspy sock-puppet voice, nervous and fast.",
        params={"text": LINE * 2},
        n_outputs=3,
    )
    request = backend.build(s, resolve(s))
    paths = await backend.run(request, tmp_path)
    assert len(paths) == 3
    voices = [voice_of(p.read_bytes()) for p in paths]
    ids = [v["generated_voice_id"] for v in voices if v is not None]
    assert len(set(ids)) == 3 and all(i.startswith("fake") for i in ids)
    frequencies = [tone_frequency(p.read_bytes()) for p in paths]
    for index, frequency in enumerate(frequencies):
        assert frequency == pytest.approx(fingerprint_frequency(s.prompt, index), abs=2)
    assert all(wav_seconds(p.read_bytes()) == pytest.approx(len(LINE) * 2 / 15, abs=0.01)
               for p in paths)  # fmt: skip


@pytest.mark.parametrize(
    ("operator", "kwargs", "message"),
    [
        ("tts", {"params": {}}, "params.voice_id"),
        ("tts", {"n_outputs": 2}, "one output per request"),
        ("voice_design", {"n_outputs": 4}, "4 outputs, allowed 1-3"),
    ],
)
def test_audio_specs_are_checked(operator: str, kwargs: dict[str, object], message: str) -> None:
    backend = audio()
    with pytest.raises((ProviderError, ValueError), match=message):
        s = audio_spec(operator, **kwargs)
        backend.build(s, resolve(s))
    assert backend.calls == []


async def test_audio_failures(tmp_path: Path) -> None:
    backend = audio(failures=FakeFailures(script=[ErrorCode.OVERLOADED]))
    s = audio_spec()
    request = backend.build(s, resolve(s))
    with pytest.raises(ProviderUnavailable):
        await backend.run(request, tmp_path)
    assert len(await backend.run(request, tmp_path)) == 1
    assert len(backend.calls) == 2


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
