"""L2-07: voices on fal (ADR 0010). A ready voice says a line in one call; a designed voice is
its own clip, read again then spoken with. Requests are checked against the schemas fal
publishes, answers are recorded here (no network), outputs are WAVs that name their voice."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from studio_core.config import MediaConfig, load_voices_config
from studio_core.errors import ConfigError, ProviderError
from studio_core.ir.generation import RefRole
from studio_core.media import MediaTools
from studio_core.media.fingerprint import tone_frequency
from studio_core.media.synth import tone_wav, voice_of
from studio_core.providers.base import AudioBackend
from studio_core.providers.fal_voice import FalElevenVoiceBackend, FalQwenVoiceBackend
from studio_core.providers.registry import load_capabilities
from tests.factories import resolve, spec

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
MEDIA = MediaTools(MediaConfig())
LINE = "Personne ne disparaît ici. On ressort juste un peu plus propre."
DESCRIPTION = "An old man's warm, slightly hoarse voice, slow and kind."


class Fal:
    """fal's side: every request received, a tone per voice call."""

    def __init__(self, *, fail_from: int = 99) -> None:
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.fail_from = fail_from

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "v3.fal.media":
            tone = int(request.url.path.rsplit("/", 1)[1].split(".")[0])
            return httpx.Response(200, content=tone_wav(1.0, frequency=tone, sample_rate=22_050))
        assert request.headers["authorization"] == "Key test-key-not-a-secret"
        endpoint = request.url.path.strip("/")
        self.requests.append((endpoint, json.loads(request.content)))
        rank = len(self.requests)
        if rank >= self.fail_from:
            return httpx.Response(422, json={"detail": "This voice is refused."})
        if endpoint.endswith("clone-voice/1.7b"):
            return httpx.Response(
                200, json={"speaker_embedding": {"url": "https://v3.fal.media/files/speaker.st"}}
            )
        return httpx.Response(
            200,
            json={"audio": {"url": f"https://v3.fal.media/files/{400 + rank * 50}.mp3"}},
            headers={"x-fal-request-id": f"req-{rank}"},
        )


def backend(backend_id: str, fal: Fal | None = None, **kwargs: Any) -> Any:
    kwargs.setdefault("api_key", "test-key-not-a-secret")
    kwargs.setdefault("media", MEDIA)
    if fal is not None:
        kwargs["client"] = httpx.AsyncClient(transport=httpx.MockTransport(fal))
    return CAPS.build(backend_id, **kwargs)


def files(folder: Path) -> list[Path]:
    return list(folder.iterdir())


def audio(backend_id: str, operator: str = "tts", **kwargs: Any) -> Any:
    kwargs.setdefault("images", 0)
    kwargs.setdefault("prompt", LINE)
    return spec(media="audio", operator=operator, backend_id=backend_id, **kwargs)


# ------------------------------------------------------------------ ready voices
def test_the_library_is_what_fal_accepts() -> None:
    config = load_voices_config(CONFIG, [m.voices for m in CAPS if m.voices])
    caps = CAPS.get("fal.eleven-v3")
    assert caps.voices is not None
    schema = (Path(__file__).resolve().parents[2]).joinpath(
        "packages/core/studio_core/providers/schemas/fal/fal-ai_elevenlabs_tts_eleven-v3.json"
    )
    for voice in config.libraries[caps.voices].voices:
        assert voice.id in schema.read_text()
    with pytest.raises(ConfigError, match="no library nobody"):
        load_voices_config(CONFIG, ["nobody"])


def test_a_ready_voice_request() -> None:
    eleven = backend("fal.eleven-v3")
    assert isinstance(eleven, FalElevenVoiceBackend) and isinstance(eleven, AudioBackend)
    s = audio("fal.eleven-v3", params={"voice_id": "George"})
    request = eleven.build(s, resolve(s))
    assert request.body == {
        "endpoint": "fal-ai/elevenlabs/tts/eleven-v3",
        "input": {"text": LINE, "voice": "George", "output_format": "mp3_44100_128"},
    }
    assert request.estimated_cost_usd == pytest.approx(0.10 * len(LINE) / 1000, abs=1e-4)
    nobody = audio("fal.eleven-v3", params={})
    with pytest.raises(ProviderError, match="voice_id is required"):
        eleven.build(nobody, resolve(nobody))


async def test_a_ready_voice_speaks_and_the_file_names_it(tmp_path: Path) -> None:
    fal = Fal()
    eleven = backend("fal.eleven-v3", fal)
    s = audio("fal.eleven-v3", params={"voice_id": "George"})
    request = eleven.build(s, resolve(s))
    (path,) = await eleven.run(request, tmp_path)
    assert [p.name for p in files(tmp_path)] == [path.name]  # the compressed file is not kept
    data = path.read_bytes()
    assert tone_frequency(data) == pytest.approx(450, abs=2)
    assert voice_of(data) == {
        "provider": "elevenlabs",
        "voice_id": "George",
        "model_id": "eleven-v3",
        "text": LINE,
    }
    billing = eleven.pop_billing(request.request_hash)
    assert billing is not None and billing.request_id == "req-1"


# ------------------------------------------------------------------ designed voices
async def test_a_design_gives_one_voice_per_call(tmp_path: Path) -> None:
    fal = Fal()
    qwen = backend("fal.qwen3-voice", fal)
    assert isinstance(qwen, FalQwenVoiceBackend) and isinstance(qwen, AudioBackend)
    s = audio(
        "fal.qwen3-voice", "voice_design", prompt=DESCRIPTION, params={"text": LINE}, n_outputs=3
    )
    request = qwen.build(s, resolve(s))
    assert request.body["calls"] == 3
    assert request.estimated_cost_usd == pytest.approx(0.09 * len(LINE) * 3 / 1000, abs=1e-4)
    paths = await qwen.run(request, tmp_path)
    assert [e for e, _ in fal.requests] == ["fal-ai/qwen-3-tts/voice-design/1.7b"] * 3
    assert fal.requests[0][1] == {
        "text": LINE,
        "prompt": DESCRIPTION,
        "language": "Auto",
        "max_new_tokens": 200,
    }
    voices = [voice_of(p.read_bytes()) for p in paths]
    assert len({v["generated_voice_id"] for v in voices if v}) == 3
    assert all(v and v["text"] == LINE for v in voices)
    no_line = audio("fal.qwen3-voice", "voice_design", prompt=DESCRIPTION, params={})
    with pytest.raises(ProviderError, match=r"params\.text"):
        qwen.build(no_line, resolve(no_line))


async def test_a_preview_that_fails_does_not_lose_the_others(tmp_path: Path) -> None:
    qwen = backend("fal.qwen3-voice", Fal(fail_from=3))
    s = audio(
        "fal.qwen3-voice", "voice_design", prompt=DESCRIPTION, params={"text": LINE}, n_outputs=3
    )
    assert len(await qwen.run(qwen.build(s, resolve(s)), tmp_path)) == 2
    refused = backend("fal.qwen3-voice", Fal(fail_from=1))
    with pytest.raises(ProviderError, match="This voice is refused"):
        await refused.run(refused.build(s, resolve(s)), tmp_path / "none")


async def test_a_designed_voice_speaks_from_its_clip(tmp_path: Path) -> None:
    fal = Fal()
    qwen = backend("fal.qwen3-voice", fal)
    s = audio("fal.qwen3-voice", audios=1, params={"voice_text": "Je plie les draps."})
    refs = resolve(s)
    clip = refs.items[0]
    assert clip.item.role is RefRole.VOICE
    request = qwen.build(s, refs)
    # The stored request says everything: the clip, what it says, then the line.
    assert request.body["voice"] == {
        "endpoint": "fal-ai/qwen-3-tts/clone-voice/1.7b",
        "input": {"audio_url": clip.url, "reference_text": "Je plie les draps."},
        "clip_sha256": clip.item.sha256,
    }
    assert request.body["endpoint"] == "fal-ai/qwen-3-tts/text-to-speech/1.7b"
    (path,) = await qwen.run(request, tmp_path)
    assert [e.rsplit("/", 2)[1] for e, _ in fal.requests] == ["clone-voice", "text-to-speech"]
    spoken = fal.requests[1][1]
    assert spoken["text"] == LINE
    assert spoken["speaker_voice_embedding_file_url"] == "https://v3.fal.media/files/speaker.st"
    voice = voice_of(path.read_bytes())
    assert voice is not None and voice["clip_sha256"] == clip.item.sha256

    alone = audio("fal.qwen3-voice", params={})
    with pytest.raises(ProviderError, match="exactly one voice"):
        qwen.build(alone, resolve(alone))
