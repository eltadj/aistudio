"""The words said in a sound, each with its time (docs/plan.md 15 and 18; tickets M8-03, M6-04).

`Transcriber` is the port: ElevenLabs Scribe on fal in production (`FalTranscriber`), a fake that
reads what the fake clips say of themselves elsewhere. Its words never reach the screen as a
text: the subtitles are those of the script, and the checks compare the two.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import httpx
from pydantic import SecretStr

from studio_core.config import SpeechConfig
from studio_core.errors import ConfigError, ProviderError
from studio_core.media import MediaTools
from studio_core.media.fingerprint import TEXT_KEY
from studio_core.providers.base import ErrorCode, provider_exception
from studio_core.providers.fal_muse import DEFAULT_RUN_URL, FalBackend
from studio_core.providers.fal_schema import input_problems
from studio_core.providers.pricing import PriceBook


@dataclass(frozen=True)
class Word:
    text: str
    start_s: float
    end_s: float
    speaker: str = ""  # who the model thinks speaks: a label of this sound only

    def to_json(self) -> list[Any]:
        return [self.text, self.start_s, self.end_s, self.speaker]


@dataclass(frozen=True)
class Heard:
    words: list[Word]
    request_id: str | None = None  # the provider's, to find the call on its bill


class Transcriber(Protocol):
    provider: str  # its name in the ledger and in config/pricing.yaml

    def price(self, seconds: float) -> Decimal: ...

    def request(self, url: str) -> dict[str, Any]:
        """Exactly what is sent, for the sound at this address."""
        ...

    async def words(self, sound: Path, request: dict[str, Any]) -> Heard: ...


class FalTranscriber:
    """ElevenLabs Scribe v2 on fal: one synchronous call per sound.

    POST {run}/fal-ai/elevenlabs/speech-to-text/scribe-v2   {audio_url} -> {"words": [...]}
    """

    def __init__(
        self,
        config: SpeechConfig,
        prices: PriceBook,
        *,
        api_key: str | SecretStr | None,
        client: httpx.AsyncClient | None = None,
        run_url: str = DEFAULT_RUN_URL,
    ) -> None:
        secret = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not secret:
            raise ConfigError(f"{config.provider}: FAL_KEY is not set")
        self.config = config
        self.provider = config.provider
        self.prices = prices
        self.run_url = run_url
        self._headers = {"Authorization": f"Key {secret}"}
        self._client = client or httpx.AsyncClient(timeout=config.timeout_s)

    def price(self, seconds: float) -> Decimal:
        return self.prices.quote_units(self.provider, seconds / 60).usd

    def request(self, url: str) -> dict[str, Any]:
        # No language is given: a story may mix several, and the model finds them.
        payload = {"audio_url": url, "tag_audio_events": False, "diarize": True}
        if problems := input_problems(self.config.endpoint, payload):
            raise provider_exception(ErrorCode.INVALID, f"{self.provider}: {problems[0]}")
        return {"endpoint": self.config.endpoint, "input": payload}

    async def words(self, sound: Path, request: dict[str, Any]) -> Heard:
        what = f"POST {request['endpoint']}"
        try:
            response = await self._client.post(
                f"{self.run_url}/{request['endpoint']}",
                headers=self._headers,
                json=request["input"],
            )
        except httpx.HTTPError as exc:
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.provider}: {what} failed: {exc}"
            ) from exc
        if response.status_code >= 400:
            _, message, _ = FalBackend.error_info(_json(response))
            code = ErrorCode.OVERLOADED if response.status_code >= 500 else ErrorCode.INVALID
            raise provider_exception(
                code, f"{self.provider}: {what} -> {response.status_code}: {message or ''}"
            )
        found = _json(response).get("words")
        if not isinstance(found, list):
            raise ProviderError(f"{self.provider}: no words in the response")
        words = [
            Word(
                text=str(w["text"]),
                start_s=float(w["start"]),
                end_s=float(w["end"]),
                speaker=str(w.get("speaker_id") or ""),
            )
            for w in found
            if w.get("type", "word") == "word" and w.get("start") is not None
        ]
        return Heard(words, response.headers.get("x-fal-request-id"))


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


class FakeTranscriber:
    """Hears what a fake clip says of itself: its lines are in the metadata of the file, which
    FFmpeg keeps when it takes the sound out of the clip."""

    provider = "fake.transcriber"

    def __init__(self, media: MediaTools) -> None:
        self.media = media
        self.heard: list[Path] = []

    def price(self, seconds: float) -> Decimal:
        return Decimal(0)

    def request(self, url: str) -> dict[str, Any]:
        return {"endpoint": self.provider, "input": {"audio_url": url}}

    async def words(self, sound: Path, request: dict[str, Any]) -> Heard:
        self.heard.append(sound)
        return Heard(words_in(await self.media.comment(sound)))


def words_in(comment: str | None) -> list[Word]:
    """Word by word, the lines a fake clip says it holds."""
    return [
        word
        for line in spoken_in(comment)
        for word in _evenly(line["text"], line["start"], line["end"], line["speaker"])
    ]


def spoken_in(comment: str | None) -> list[dict[str, Any]]:
    """The lines a fake clip says it holds: {speaker, text, start, end}."""
    if not comment:
        return []
    try:
        data = json.loads(comment.removeprefix(f"{TEXT_KEY}="))
    except json.JSONDecodeError:
        return []
    said = data.get("said") if isinstance(data, dict) else None
    return said if isinstance(said, list) else []


def _evenly(text: str, start: float, end: float, speaker: str) -> list[Word]:
    words = text.split()
    total = sum(len(w) for w in words) or 1
    out, at = [], start
    for word in words:
        till = at + (end - start) * len(word) / total
        out.append(Word(word, round(at, 3), round(till, 3), speaker))
        at = till
    return out


# ---------------------------------------------------------------- without any model
def speech_spans(
    silences: Sequence[tuple[float, float]], seconds: float, *, shortest: float = 0.12
) -> list[tuple[float, float]]:
    """When there is something to hear: what the silences leave."""
    found, at = [], 0.0
    for start, end in [*silences, (seconds, seconds)]:
        if start - at >= shortest:
            found.append((round(at, 3), round(start, 3)))
        at = max(at, end)
    return found


def dump_words(words: Sequence[Word]) -> bytes:
    body = {"words": [w.to_json() for w in words]}
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()


def load_words(data: bytes) -> list[Word]:
    return [Word(*w) for w in json.loads(data)["words"]]


__all__ = [
    "FakeTranscriber",
    "FalTranscriber",
    "Heard",
    "Transcriber",
    "Word",
    "dump_words",
    "load_words",
    "speech_spans",
    "spoken_in",
    "words_in",
]
