"""ElevenLabs: temporary voices and voice design (docs/plan.md, sections 10 and 17.6 step 11).

    POST /v1/text-to-speech/{voice_id}?output_format=pcm_24000   {text, model_id, ...} -> PCM
    POST /v1/text-to-voice/design?output_format=pcm_24000        {voice_description, ...}
         -> {"previews": [{"audio_base_64", "generated_voice_id", ...}], "text"}

One adapter, one operator per capabilities entry: `elevenlabs.tts` speaks a spec's prompt
with `params.voice_id` (and optional `voice_settings`, `language_code`, `seed`);
`elevenlabs.voice-design` (supports.voice_design) turns the prompt, a voice description, into
N previews spoken with `params.text` (100 to 1000 characters; generated when absent).

Both calls are synchronous. The raw PCM is wrapped in a WAV file whose comment (RIFF INFO,
read by ffprobe as `comment`) is JSON naming the voice: `voice_id` for speech,
`generated_voice_id` for a preview, so the chosen preview can become a saved voice later.
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from studio_core.errors import ConfigError, ProviderError
from studio_core.ir.lab import GenerationSpec
from studio_core.media.synth import voice_comment, wav_bytes
from studio_core.providers.base import (
    ErrorCode,
    ModelCapabilities,
    ProviderRequest,
    ResolvedReferences,
    check_spec,
    provider_exception,
)
from studio_core.providers.http import ErrorInfo, HttpBackend, output_stem
from studio_core.providers.pricing import PriceBook

DEFAULT_BASE_URL = "https://api.elevenlabs.io/v1"
DEFAULT_OUTPUT_FORMAT = "pcm_24000"  # raw 16-bit mono PCM at 24 kHz, on every plan
VOICE_ID = re.compile(r"^[A-Za-z0-9]{8,64}$")
VOICE_SETTINGS = {"stability", "similarity_boost", "style", "use_speaker_boost", "speed"}
DESIGN_TEXT = (100, 1000)  # characters of a preview line
DESCRIPTION = (20, 1000)  # characters of a voice description
DESIGN_PARAMS = {"guidance_scale", "loudness", "seed"}


class ElevenLabsVoiceBackend(HttpBackend):
    """Implements AudioBackend for `elevenlabs.tts` and `elevenlabs.voice-design`."""

    codes = {
        "too_many_concurrent_requests": ErrorCode.RATE_LIMITED,
        "rate_limit_exceeded": ErrorCode.RATE_LIMITED,
        "system_busy": ErrorCode.OVERLOADED,
        "content_policy_violation": ErrorCode.CONTENT_POLICY,
        "voice_not_found": ErrorCode.INVALID,
        "max_character_limit_exceeded": ErrorCode.INVALID,
        "invalid_voice_description": ErrorCode.INVALID,
        "value_error": ErrorCode.INVALID,
    }

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        api_key: str | SecretStr | None,
        base_url: str = DEFAULT_BASE_URL,
        output_format: str = DEFAULT_OUTPUT_FORMAT,
        client: httpx.AsyncClient | None = None,
        http_timeout_s: float = 120.0,
        prices: PriceBook | None = None,
    ) -> None:
        secret = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not secret:
            raise ConfigError(f"{caps.backend_id}: ELEVENLABS_API_KEY is not set")
        if caps.model is None:
            raise ConfigError(f"{caps.backend_id}: capabilities name no model")
        if not re.fullmatch(r"pcm_\d{4,6}", output_format):
            raise ConfigError(f"{caps.backend_id}: output format {output_format} is not raw PCM")
        super().__init__(client, http_timeout_s, prices)
        self.caps = caps
        self.backend_id = caps.backend_id
        self.base_url = base_url.rstrip("/")
        self.output_format = output_format
        self.sample_rate = int(output_format.split("_")[1])
        self.operator = "voice_design" if caps.supports.voice_design else "tts"
        self._headers = {"xi-api-key": secret}

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    @staticmethod
    def error_info(payload: Any) -> ErrorInfo:
        """{"detail": {"status", "message"}}, {"detail": [{"type", "msg"}]} or {"detail": str}."""
        detail = payload.get("detail") if isinstance(payload, Mapping) else None
        if isinstance(detail, Mapping):
            status, message = detail.get("status"), detail.get("message")
            return (
                status if isinstance(status, str) else None,
                message if isinstance(message, str) else None,
                None,
            )
        if isinstance(detail, list) and detail and isinstance(detail[0], Mapping):
            kind = detail[0].get("type")
            message = "; ".join(str(d.get("msg", "")) for d in detail if isinstance(d, Mapping))
            return (kind if isinstance(kind, str) else None), message or None, None
        if isinstance(detail, str):
            return None, detail, None
        return None, None, None

    # ------------------------------------------------------------ pure builder
    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """tts or voice_design, whichever this entry does (docs/plan.md, section 10)."""
        check_spec(self.caps, spec, refs)
        if spec.operator != self.operator:
            raise provider_exception(
                ErrorCode.INVALID, f"{self.backend_id} does {self.operator}, not {spec.operator}"
            )
        if spec.operator == "tts":
            if spec.n_outputs != 1:
                raise self._refuse("tts makes one output per request")
            return self._speech(spec)
        return self._design(spec)

    def _refuse(self, detail: str) -> Exception:
        return provider_exception(ErrorCode.INVALID, f"{self.backend_id}: {detail}")

    def _seed(self, spec: GenerationSpec, payload: dict[str, Any]) -> None:
        seed = spec.params.get("seed")
        if seed is None:
            return
        if not self.caps.supports.seed or not isinstance(seed, int) or isinstance(seed, bool):
            raise self._refuse("params.seed must be an integer (and supported)")
        payload["seed"] = seed

    def _speech(self, spec: GenerationSpec) -> ProviderRequest:
        voice_id = spec.params.get("voice_id")
        if not isinstance(voice_id, str) or not VOICE_ID.match(voice_id):
            raise self._refuse("params.voice_id is required (an ElevenLabs voice id)")
        payload: dict[str, Any] = {"text": spec.prompt, "model_id": self.caps.model}
        settings = spec.params.get("voice_settings")
        if settings is not None:
            if not isinstance(settings, Mapping) or not set(settings) <= VOICE_SETTINGS:
                raise self._refuse(f"params.voice_settings takes {sorted(VOICE_SETTINGS)}")
            payload["voice_settings"] = dict(settings)
        language = spec.params.get("language_code")
        if language is not None:
            if not isinstance(language, str) or not re.fullmatch(r"[a-z]{2,3}", language):
                raise self._refuse("params.language_code is an ISO 639 code")
            payload["language_code"] = language
        self._seed(spec, payload)
        body = {
            "endpoint": f"/text-to-speech/{voice_id}",
            "query": {"output_format": self.output_format},
            "input": payload,
            "outputs": 1,
        }
        return ProviderRequest.of(self.backend_id, body, self.estimate_units(len(spec.prompt)))

    def _design(self, spec: GenerationSpec) -> ProviderRequest:
        description = spec.prompt.strip()
        if not DESCRIPTION[0] <= len(description) <= DESCRIPTION[1]:
            raise self._refuse(
                f"a voice description has {DESCRIPTION[0]}-{DESCRIPTION[1]} characters"
            )
        payload: dict[str, Any] = {"voice_description": description, "model_id": self.caps.model}
        text = spec.params.get("text")
        if text is None:
            payload["auto_generate_text"] = True
        elif isinstance(text, str) and DESIGN_TEXT[0] <= len(text) <= DESIGN_TEXT[1]:
            payload["text"] = text
        else:
            raise self._refuse(
                f"params.text, the preview line, has {DESIGN_TEXT[0]}-{DESIGN_TEXT[1]} characters"
            )
        for name in sorted(DESIGN_PARAMS - {"seed"}):
            value = spec.params.get(name)
            if value is not None:
                if not isinstance(value, int | float) or isinstance(value, bool):
                    raise self._refuse(f"params.{name} must be a number")
                payload[name] = value
        self._seed(spec, payload)
        body = {
            "endpoint": "/text-to-voice/design",
            "query": {"output_format": self.output_format},
            "input": payload,
            "outputs": spec.n_outputs,
        }
        chars = len(text) if isinstance(text, str) else DESIGN_TEXT[0]
        return ProviderRequest.of(self.backend_id, body, self.estimate_units(chars))

    # ------------------------------------------------------------ network
    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]:
        """Call ElevenLabs and write one WAV per output (speech, or each preview kept)."""
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        endpoint = str(req.body.get("endpoint", ""))
        speech = endpoint.startswith("/text-to-speech/")
        if not speech and endpoint != "/text-to-voice/design":
            raise provider_exception(ErrorCode.INVALID, f"unknown endpoint {endpoint!r}")
        response = await self.send(
            "POST",
            f"{self.base_url}{endpoint}",
            self._headers,
            params=req.body.get("query"),
            json=req.body["input"],
            timeout=self.caps.timeout_s,
        )
        if speech:
            comment = voice_comment(
                "elevenlabs",
                voice_id=endpoint.rsplit("/", 1)[1],
                model_id=req.body["input"]["model_id"],
            )
            return [await self._save(response.content, dest_dir, output_stem(req, 0), comment)]
        return await self._save_previews(req, response, dest_dir)

    async def _save_previews(
        self, req: ProviderRequest, response: httpx.Response, dest_dir: Path
    ) -> list[Path]:
        data = response.json()
        previews = data.get("previews") if isinstance(data, Mapping) else None
        if not isinstance(previews, list) or not previews:
            raise ProviderError(f"{self.backend_id}: no preview in the response")
        line = data.get("text") if isinstance(data.get("text"), str) else None
        paths = []
        for index, preview in enumerate(previews[: int(req.body.get("outputs", len(previews)))]):
            encoded = preview.get("audio_base_64") if isinstance(preview, Mapping) else None
            voice = preview.get("generated_voice_id") if isinstance(preview, Mapping) else None
            if not isinstance(encoded, str) or not isinstance(voice, str) or not voice:
                raise ProviderError(f"{self.backend_id}: preview {index + 1} is incomplete")
            try:
                pcm = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ProviderError(
                    f"{self.backend_id}: preview {index + 1} is not base64"
                ) from exc
            comment = voice_comment(
                "elevenlabs",
                generated_voice_id=voice,
                model_id=req.body["input"]["model_id"],
                text=line,
            )
            paths.append(await self._save(pcm, dest_dir, output_stem(req, index), comment))
        return paths

    async def _save(self, audio: bytes, dest_dir: Path, stem: str, comment: str) -> Path:
        if not audio:
            raise ProviderError(f"{self.backend_id}: empty audio")
        if audio[:4] in (b"RIFF", b"ID3\x03", b"ID3\x04") or audio[:2] == b"\xff\xfb":
            raise ProviderError(f"{self.backend_id}: expected raw PCM ({self.output_format})")
        if len(audio) % 2:
            raise ProviderError(f"{self.backend_id}: odd PCM length, not 16-bit samples")
        data = wav_bytes(audio, sample_rate=self.sample_rate, comment=comment)
        return await self.save_audio(data, dest_dir, stem)
