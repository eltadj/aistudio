"""Voices on fal, with the fal key alone (L2-07, ADR 0010).

Ready voices (`fal.eleven-v3`), one call per line:

    POST {run}/fal-ai/elevenlabs/tts/eleven-v3            {text, voice} -> {"audio": {"url"}}

`voice` is one of the preset names fal publishes (config/voices.yaml), given as
`params.voice_id`. The text may carry v3's own marks of delivery (`[whispers]`).

Voices made from a description (`fal.qwen3-voice`):

    POST {run}/fal-ai/qwen-3-tts/voice-design/1.7b        {prompt, text} -> {"audio": {"url"}}
    POST {run}/fal-ai/qwen-3-tts/clone-voice/1.7b         {audio_url, reference_text}
         -> {"speaker_embedding": {"url"}}
    POST {run}/fal-ai/qwen-3-tts/text-to-speech/1.7b      {text, speaker_voice_embedding_file_url}

The provider keeps no identifier of a designed voice: the voice IS the clip a person chose, in
our store. Speaking a line reads that clip again (an audio reference of role voice, with the
words it says in `params.voice_text`), then synthesises the line: two calls, one generation. The
stored request holds both; only the address of the embedding, given by the first call, is added
when the second leaves.

fal answers with a compressed file: it is decoded into a WAV whose comment names the voice, like
every voice output of the studio.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from studio_core.errors import ConfigError, ProviderError
from studio_core.ir.generation import RefRole
from studio_core.ir.lab import GenerationSpec
from studio_core.logging import get_logger
from studio_core.media import MediaTools
from studio_core.media.synth import voice_comment, wav_bytes
from studio_core.providers.base import (
    ErrorCode,
    ModelCapabilities,
    ProviderRequest,
    ResolvedReferences,
    check_spec,
    provider_exception,
)
from studio_core.providers.fal_muse import FalBackend
from studio_core.providers.http import output_stem
from studio_core.providers.pricing import PriceBook

SPEECH_CHARS = 5000  # longest line ElevenLabs v3 takes
DESIGN = "voice-design/1.7b"
CLONE = "clone-voice/1.7b"
SPEAK = "text-to-speech/1.7b"
# What reading the clip again adds to a line: 0.0008 $ a minute of sound, in characters.
CLIP_CHARS = 10
# Codec tokens the model may write: about 12.5 a second for 15 characters a second, doubled so
# that a slow reading is never cut. fal's own default (200) stops after sixteen seconds.
TOKENS_PER_CHAR, TOKENS_MIN, TOKENS_MAX = 2, 200, 8192

log = get_logger("providers.fal_voice")


class FalVoiceBackend(FalBackend):
    """One synchronous call, one sound file, kept as a WAV that names its voice."""

    takes_media = True  # BackendPool gives the FFmpeg tools
    sample_rate = 24_000

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        api_key: str | SecretStr | None,
        media: MediaTools | None = None,
        client: httpx.AsyncClient | None = None,
        prices: PriceBook | None = None,
        **urls: str,
    ) -> None:
        super().__init__(caps, api_key=api_key, client=client, prices=prices, **urls)  # type: ignore[arg-type]
        self.media = media

    def _refuse(self, why: str) -> Exception:
        return provider_exception(ErrorCode.INVALID, f"{self.backend_id}: {why}")

    async def _post(self, endpoint: str, payload: Mapping[str, Any]) -> httpx.Response:
        return await self.send(
            "POST",
            f"{self.run_url}/{endpoint}",
            self._headers,
            json=dict(payload),
            timeout=self.caps.timeout_s,
        )

    def _url_of(self, response: httpx.Response, field: str) -> str:
        data = response.json()
        file = data.get(field) if isinstance(data, Mapping) else None
        url = file.get("url") if isinstance(file, Mapping) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ProviderError(f"{self.backend_id}: no {field} in the response")
        return url

    async def _keep_sound(self, url: str, dest_dir: Path, stem: str, comment: str) -> Path:
        if self.media is None:
            raise ConfigError(f"{self.backend_id}: decoding a voice needs FFmpeg")
        raw = await self.stream_to(url, dest_dir / f"{stem}.download", {})
        try:
            pcm = await self.media.pcm(raw, sample_rate=self.sample_rate)
        finally:
            await asyncio.to_thread(raw.unlink, missing_ok=True)
        if not pcm:
            raise ProviderError(f"{self.backend_id}: empty audio")
        data = wav_bytes(pcm, sample_rate=self.sample_rate, comment=comment)
        return await self.save_audio(data, dest_dir, stem)

    def _check_own(self, req: ProviderRequest, endpoints: tuple[str, ...]) -> str:
        endpoint = str(req.body.get("endpoint", ""))
        if req.backend_id != self.backend_id or endpoint not in endpoints:
            raise self._refuse(f"request built for {req.backend_id} ({endpoint!r})")
        return endpoint


class FalElevenVoiceBackend(FalVoiceBackend):
    """Implements AudioBackend for `fal.eleven-v3`: a line said by a ready voice."""

    sample_rate = 44_100

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        check_spec(self.caps, spec, refs)
        voice = spec.params.get("voice_id")
        if not isinstance(voice, str) or not voice:
            raise self._refuse("params.voice_id is required (a voice of config/voices.yaml)")
        if len(spec.prompt) > SPEECH_CHARS:
            raise self._refuse(f"a line has at most {SPEECH_CHARS} characters")
        payload: dict[str, Any] = {
            "text": spec.prompt,
            "voice": voice,
            "output_format": "mp3_44100_128",
        }
        stability = spec.params.get("stability")
        if stability is not None:
            payload["stability"] = stability
        body = {"endpoint": self.model, "input": payload}
        self.check_schema(body)
        return ProviderRequest.of(self.backend_id, body, self.estimate_units(len(spec.prompt)))

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]:
        endpoint = self._check_own(req, (self.model,))
        payload = req.body["input"]
        response = await self._post(endpoint, payload)
        self._keep_billing(req, response, response.json())
        comment = voice_comment(
            "elevenlabs", voice_id=payload["voice"], model_id="eleven-v3", text=payload["text"]
        )
        url = self._url_of(response, "audio")
        return [await self._keep_sound(url, dest_dir, output_stem(req, 0), comment)]


class FalQwenVoiceBackend(FalVoiceBackend):
    """Implements AudioBackend for `fal.qwen3-voice`: designs a voice from its description, and
    speaks with the clip of a designed voice."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        check_spec(self.caps, spec, refs)
        return self._design(spec) if spec.operator == "voice_design" else self._speak(spec, refs)

    @staticmethod
    def _tokens(text: str) -> int:
        return min(TOKENS_MAX, max(TOKENS_MIN, len(text) * TOKENS_PER_CHAR))

    def _design(self, spec: GenerationSpec) -> ProviderRequest:
        """N previews: the model gives one voice per call, a different one each time."""
        line = spec.params.get("text")
        if not isinstance(line, str) or not line.strip():
            raise self._refuse("params.text, the line the previews say, is required")
        payload = {
            "text": line,
            "prompt": spec.prompt.strip(),
            "language": "Auto",
            "max_new_tokens": self._tokens(line),
        }
        body = {"endpoint": f"{self.model}/{DESIGN}", "input": payload}
        self.check_schema(body)
        return ProviderRequest.of(
            self.backend_id,
            {**body, "calls": spec.n_outputs},
            self.estimate_units(len(line) * spec.n_outputs),
        )

    def _speak(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        clips = [r for r in refs.items if r.item.role is RefRole.VOICE and r.item.media == "audio"]
        if len(clips) != 1 or len(refs.items) != 1:
            raise self._refuse("a line needs exactly one voice: the clip of a designed voice")
        if spec.n_outputs != 1:
            raise self._refuse("tts makes one output per request")
        clip = clips[0]
        words = spec.params.get("voice_text")
        said = {"reference_text": words} if isinstance(words, str) and words.strip() else {}
        voice = {
            "endpoint": f"{self.model}/{CLONE}",
            "input": {"audio_url": clip.url, **said},
        }
        body = {
            "endpoint": f"{self.model}/{SPEAK}",
            "input": {
                "text": spec.prompt,
                "language": "Auto",
                **said,
                "max_new_tokens": self._tokens(spec.prompt),
            },
        }
        self.check_schema(voice)
        self.check_schema(body)
        return ProviderRequest.of(
            self.backend_id,
            {**body, "voice": {**voice, "clip_sha256": clip.item.sha256}},
            self.estimate_units(len(spec.prompt) + CLIP_CHARS),
        )

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]:
        endpoint = self._check_own(req, (f"{self.model}/{DESIGN}", f"{self.model}/{SPEAK}"))
        if endpoint.endswith(DESIGN):
            return await self._run_design(req, endpoint, dest_dir)
        voice = req.body["voice"]
        embedding = self._url_of(
            await self._post(voice["endpoint"], voice["input"]), "speaker_embedding"
        )
        payload = {**req.body["input"], "speaker_voice_embedding_file_url": embedding}
        response = await self._post(endpoint, payload)
        self._keep_billing(req, response, response.json())
        comment = voice_comment(
            "qwen",
            clip_sha256=voice["clip_sha256"],
            model_id="qwen3-tts-1.7b",
            text=payload["text"],
        )
        url = self._url_of(response, "audio")
        return [await self._keep_sound(url, dest_dir, output_stem(req, 0), comment)]

    async def _run_design(self, req: ProviderRequest, endpoint: str, dest_dir: Path) -> list[Path]:
        """The previews, asked together. One that fails does not lose the others, which are
        already paid; when none came, the first error is the generation's."""
        payload, calls = req.body["input"], int(req.body.get("calls", 1))
        answers = await asyncio.gather(
            *(self._post(endpoint, payload) for _ in range(calls)), return_exceptions=True
        )
        good = [a for a in answers if isinstance(a, httpx.Response)]
        failed = [a for a in answers if isinstance(a, BaseException)]
        if not good:
            raise failed[0]
        if failed:
            log.warning(
                "provider.output_count",
                backend=self.backend_id,
                expected=calls,
                received=len(good),
                request_hash=req.request_hash,
            )
        self._keep_billing(req, good[0], good[0].json())
        paths = []
        for index, response in enumerate(good):
            comment = voice_comment(
                "qwen",
                generated_voice_id=f"qwen{req.request_hash[:12]}{index + 1:02d}",
                model_id="qwen3-tts-voice-design-1.7b",
                text=payload["text"],
            )
            url = self._url_of(response, "audio")
            paths.append(await self._keep_sound(url, dest_dir, output_stem(req, index), comment))
        return paths
