"""M3-07: ElevenLabs temporary voices and voice design, built from a GenerationSpec.

Request bodies are snapshot-tested; answers are replayed from hand-written cassettes
(record_mode=none: no request ever reaches the network). Every output is a WAV file whose
comment names the voice (voice_id for speech, generated_voice_id for each preview)."""

from __future__ import annotations

import io
import wave
from pathlib import Path
from typing import Any

import pytest

from studio_core.errors import ConfigError, ProviderError, ProviderUnavailable, RateLimited
from studio_core.media.fingerprint import tone_frequency
from studio_core.media.synth import voice_of
from studio_core.providers.base import AudioBackend, ProviderRequest, is_retryable
from studio_core.providers.elevenlabs import ElevenLabsVoiceBackend
from studio_core.providers.registry import load_capabilities
from tests.factories import resolve, spec
from tests.snapshots import assert_snapshot
from tests.vcr_replay import Recorder, header

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
VOICE = "mira0voice0tmp01"
LINE = "That's the sock! I told you it was the sock, Gus. Nobody listens to the sock."
DESCRIPTION = "A small, raspy sock-puppet voice, nervous and fast, with a soft lisp."
PREVIEW_LINE = (
    "Psst! Over here. No, lower. I said lower! You are standing on my tail, you know. "
    "Again. Every single morning, Gus."
)


def backend(backend_id: str = "elevenlabs.tts", **kwargs: Any) -> ElevenLabsVoiceBackend:
    kwargs.setdefault("api_key", "test-key-not-a-secret")
    return CAPS.build(backend_id, **kwargs)  # type: ignore[no-any-return]


def tts_spec(**kwargs: Any):  # type: ignore[no-untyped-def]
    kwargs.setdefault("params", {"voice_id": VOICE})
    kwargs.setdefault("prompt", LINE)
    kwargs.setdefault("backend_id", "elevenlabs.tts")
    kwargs.setdefault("images", 0)
    return spec(media="audio", operator="tts", **kwargs)


def design_spec(**kwargs: Any):  # type: ignore[no-untyped-def]
    kwargs.setdefault("params", {})
    kwargs.setdefault("prompt", DESCRIPTION)
    kwargs.setdefault("n_outputs", 3)
    kwargs.setdefault("backend_id", "elevenlabs.voice-design")
    kwargs.setdefault("images", 0)
    return spec(media="audio", operator="voice_design", **kwargs)


def wav_info(path: Path) -> tuple[int, float, float]:
    """(sample rate, duration in seconds, tone frequency) of a WAV output."""
    data = path.read_bytes()
    with wave.open(io.BytesIO(data), "rb") as w:
        rate, frames = w.getframerate(), w.getnframes()
    return rate, frames / rate, tone_frequency(data)


def files(folder: Path) -> list[Path]:
    return list(folder.iterdir())


# ---------------------------------------------------------------- construction
def test_needs_a_key_and_satisfies_the_protocol() -> None:
    with pytest.raises(ConfigError, match="ELEVENLABS_API_KEY"):
        backend(api_key=None)
    with pytest.raises(ConfigError, match="not raw PCM"):
        backend(output_format="mp3_44100_128")
    assert isinstance(backend(), AudioBackend)
    assert backend().operator == "tts"
    assert backend("elevenlabs.voice-design").operator == "voice_design"


# ---------------------------------------------------------------- pure builder
def test_tts_body_snapshot() -> None:
    s = tts_spec(
        params={
            "voice_id": VOICE,
            "voice_settings": {"stability": 0.4, "similarity_boost": 0.8},
            "language_code": "en",
            "seed": 7,
        }
    )
    request = backend().build(s, resolve(s))
    assert request.body["endpoint"] == f"/text-to-speech/{VOICE}"
    assert request.body["query"] == {"output_format": "pcm_24000"}
    assert request.body["input"]["text"] == LINE
    assert request.estimated_cost_usd == pytest.approx(round(0.30 * len(LINE) / 1000, 4))
    assert_snapshot("elevenlabs/tts", request.model_dump(mode="json"))


def test_design_body_snapshots() -> None:
    auto = backend("elevenlabs.voice-design").build(design_spec(), resolve(design_spec()))
    assert auto.body["input"]["auto_generate_text"] is True and auto.body["outputs"] == 3
    assert_snapshot("elevenlabs/design_auto_text", auto.model_dump(mode="json"))
    s = design_spec(params={"text": PREVIEW_LINE, "guidance_scale": 5, "loudness": 0.5})
    request = backend("elevenlabs.voice-design").build(s, resolve(s))
    assert request.body["input"]["text"] == PREVIEW_LINE
    assert request.estimated_cost_usd == pytest.approx(round(0.30 * len(PREVIEW_LINE) / 1000, 4))
    assert_snapshot("elevenlabs/design_text", request.model_dump(mode="json"))


@pytest.mark.parametrize(
    ("backend_id", "make", "message"),
    [
        ("elevenlabs.tts", lambda: tts_spec(params={}), "params.voice_id is required"),
        ("elevenlabs.tts", lambda: tts_spec(params={"voice_id": "x"}), "voice_id is required"),
        (
            "elevenlabs.tts",
            lambda: tts_spec(params={"voice_id": VOICE, "voice_settings": {"pitch": 2}}),
            "voice_settings takes",
        ),
        (
            "elevenlabs.tts",
            lambda: tts_spec(params={"voice_id": VOICE, "seed": "7"}),
            "seed must be an integer",
        ),
        ("elevenlabs.tts", lambda: tts_spec(n_outputs=2), "2 outputs"),
        (
            "elevenlabs.tts",
            lambda: design_spec(backend_id="elevenlabs.tts", n_outputs=1),
            "operator voice_design not supported",
        ),
        (
            "elevenlabs.voice-design",
            lambda: tts_spec(backend_id="elevenlabs.voice-design"),
            "operator tts not supported",
        ),
        ("elevenlabs.voice-design", lambda: design_spec(prompt="Raspy."), "20-1000 characters"),
        (
            "elevenlabs.voice-design",
            lambda: design_spec(params={"text": "Too short."}),
            "params.text, the preview line, has 100-1000",
        ),
        ("elevenlabs.voice-design", lambda: design_spec(n_outputs=4), "4 outputs"),
        (
            "elevenlabs.voice-design",
            lambda: design_spec(params={"loudness": "loud"}),
            "loudness must be a number",
        ),
        ("elevenlabs.tts", lambda: tts_spec(images=1), "0 reference image"),
    ],
)
def test_build_refuses_before_sending(backend_id: str, make: Any, message: str) -> None:
    s = make()
    with pytest.raises(ProviderError, match=message) as refused:
        backend(backend_id).build(s, resolve(s))
    assert refused.value.extra["provider_code"] == "invalid" and not is_retryable(refused.value)


# ---------------------------------------------------------------- network (cassettes)
async def test_tts_writes_one_wav_naming_its_voice(tmp_path: Path) -> None:
    rec = Recorder("elevenlabs")
    adapter = backend()
    request = adapter.build(tts_spec(), resolve(tts_spec()))
    with rec.cassette("tts_ok") as cassette:
        paths = await adapter.run(request, tmp_path)
    assert cassette.all_played
    assert [p.name for p in paths] == [f"{request.request_hash[:16]}-01.wav"]
    rate, duration, frequency = wav_info(paths[0])
    assert (rate, duration) == (24000, pytest.approx(0.1)) and abs(frequency - 440) < 15
    assert voice_of(paths[0].read_bytes()) == {
        "provider": "elevenlabs",
        "voice_id": VOICE,
        "model_id": "eleven_multilingual_v2",
    }
    sent = rec.sent[0]
    assert "output_format=pcm_24000" in sent.uri
    assert header(sent, "xi-api-key") == "test-key-not-a-secret"


@pytest.mark.parametrize("n", [3, 2])
async def test_a_design_stores_n_previews(n: int, tmp_path: Path) -> None:
    adapter = backend("elevenlabs.voice-design")
    s = design_spec(n_outputs=n)
    request = adapter.build(s, resolve(s))
    with Recorder("elevenlabs").cassette("design_ok"):
        paths = await adapter.run(request, tmp_path)
    assert len(paths) == n and len({p.read_bytes() for p in paths}) == n
    voices = [voice_of(p.read_bytes()) for p in paths]
    assert [v["generated_voice_id"] for v in voices if v] == [
        f"gv0Mira0preview{i}" for i in range(1, n + 1)
    ]
    assert all(v and v["model_id"] == "eleven_multilingual_ttv_v2" for v in voices)
    assert all(v and v["text"].startswith("Psst!") for v in voices)
    frequencies = [wav_info(p)[2] for p in paths]
    assert [round(f / 220) * 220 for f in frequencies] == [440, 660, 880][:n]


@pytest.mark.parametrize(
    ("backend_id", "cassette", "exception", "code", "retryable"),
    [
        ("elevenlabs.tts", "tts_voice_not_found", ProviderError, "invalid", False),
        ("elevenlabs.tts", "tts_rate_limited", RateLimited, "rate_limited", True),
        ("elevenlabs.voice-design", "design_system_busy", ProviderUnavailable, "overloaded", True),
    ],
)
async def test_errors_are_normalised(
    backend_id: str,
    cassette: str,
    exception: type[Exception],
    code: str,
    retryable: bool,
    tmp_path: Path,
) -> None:
    adapter = backend(backend_id)
    s = tts_spec() if backend_id == "elevenlabs.tts" else design_spec()
    with Recorder("elevenlabs").cassette(cassette), pytest.raises(exception) as raised:
        await adapter.run(adapter.build(s, resolve(s)), tmp_path)
    assert raised.value.extra["provider_code"] == code  # type: ignore[attr-defined]
    assert is_retryable(raised.value) is retryable
    if cassette == "tts_rate_limited":
        assert raised.value.extra["retry_after"] == "20"  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("backend_id", "cassette", "message"),
    [
        ("elevenlabs.tts", "tts_mp3", "expected raw PCM"),
        ("elevenlabs.voice-design", "design_empty", "no preview"),
    ],
)
async def test_unusable_answers_leave_nothing(
    backend_id: str, cassette: str, message: str, tmp_path: Path
) -> None:
    adapter = backend(backend_id)
    s = tts_spec() if backend_id == "elevenlabs.tts" else design_spec()
    with Recorder("elevenlabs").cassette(cassette), pytest.raises(ProviderError, match=message):
        await adapter.run(adapter.build(s, resolve(s)), tmp_path)
    assert files(tmp_path) == []


async def test_a_forged_endpoint_is_never_called(tmp_path: Path) -> None:
    forged = ProviderRequest.of(
        "elevenlabs.tts", {"endpoint": "/voices/delete", "input": {"model_id": "x"}}, 0.0
    )
    rec = Recorder("elevenlabs")
    with rec.cassette("no_request"), pytest.raises(ProviderError, match="unknown endpoint"):
        await backend().run(forged, tmp_path)
    assert rec.sent == []
