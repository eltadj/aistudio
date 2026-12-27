"""fal and Claude as they answer on the wire, without the network nor a cent (ST-05).

The production rehearsal (`scripts/e2e_prod.py`) runs the studio with `STUDIO_ENV=prod`: no fake
back end, the real adapters, their real requests. Only the last metre is replaced, the HTTP
transport of each client:

- `RecordedFal` answers for `fal.run`, `queue.fal.run`, `v3.fal.media` and `api.fal.ai` with the
  response shapes of the recordings in `tests/cassettes`. Like fal, it refuses a request without
  a key or off the endpoint's published schema, and it downloads every media URL of the request
  itself: an address that does not open is the 422 fal gives. Its pictures carry the
  fingerprint of docs/plan.md 19 (prompt, first image received, index), so the browser can tell
  which request made them.
- `recorded_claude` answers `POST /v1/messages` from the scripted answers of the e2e suite,
  with a usage that is priced as a real one. Like Claude, it refuses to compile a schema as
  large as that of a script, puts a fence around an answer no schema constrains, and thinks
  before it answers: a `max_tokens` without room for both cuts the answer (ST-32, ST-33).

The first video of a process meets a busy queue (503), so every rehearsal goes through a retry
(nothing billed twice); a prompt with the word `REFUSED` meets fal's content checker.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import tempfile
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import anthropic
import httpx
import httpx2

from studio_core.media import MediaInfo, MediaTools
from studio_core.media.fingerprint import (
    TEXT_KEY,
    band_cells,
    band_values,
    fake_metadata,
    fingerprint_colour,
    fingerprint_frequency,
    fingerprint_png,
    grey,
)
from studio_core.media.synth import tone_wav
from studio_core.perception.speech import words_in
from studio_core.providers.answer_schema import CLOSE, OPEN, measure, schema_text
from studio_core.providers.anthropic_llm import AnthropicLLM, strict_schema
from studio_core.providers.fake import spoken_lines
from studio_core.providers.fal_schema import input_problems
from studio_core.providers.llm import LLMCall, LLMImage

if TYPE_CHECKING:
    from pydantic import BaseModel

    from studio_core.config import LLMConfig
    from studio_core.providers.fake import FakeLLM
    from studio_core.providers.registry import CapabilityRegistry

CDN = "https://v3.fal.media"
QUEUE = "https://queue.fal.run"
REFUSED = "REFUSED"
SAYS_ITS_COST = "fal.nano-banana-3"
VOICES = ("fal-ai/elevenlabs/tts/", "fal-ai/qwen-3-tts/")
HEARING = "fal.scribe-v2"
# Every input of the fal endpoints that is an address fal downloads.
MEDIA_FIELDS = (
    "audio_url",
    "audio_urls",
    "image_url",
    "end_image_url",
    "image_urls",
    "mask_url",
    "video_url",
    "video_urls",
    "reference_image_urls",
    "reference_video_urls",
    "reference_audio_urls",
)
VIDEO_FIELDS = ("video_url", "video_urls", "reference_video_urls")
FRAME_SIDES = {"480p": 480, "720p": 720, "768p": 768, "1080p": 1080, "2k": 1440}
SIDE_1K = 1024
NO_RATIO = "3:4"  # `auto` without a source: the model decides


def _json(status: int, body: Any, **headers: str) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


def _detail(kind: str, message: str, *loc: str) -> dict[str, Any]:
    """The error body of fal: https://docs.fal.ai/errors."""
    return {"detail": [{"loc": ["body", *loc], "msg": message, "type": kind}]}


def frame_1k(ratio: str) -> tuple[int, int]:
    """Pixels of a 1K picture of this ratio, in multiples of 16."""
    w, h = (int(part) for part in ratio.split(":"))
    scale = SIDE_1K / math.sqrt(w * h)
    return (round(w * scale / 16) * 16, round(h * scale / 16) * 16)


class RecordedFal(httpx.AsyncBaseTransport):
    """One per process, shared by the adapters (it keeps the jobs and the files it made)."""

    def __init__(
        self,
        registry: CapabilityRegistry,
        media: MediaTools,
        *,
        image_s: float = 1.0,
        video_s: float = 4.0,
        journal: Path | None = None,
    ) -> None:
        self.registry = registry
        self.media = media
        self.image_s = image_s
        self.video_s = video_s
        self.files: dict[str, tuple[str, bytes]] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        # What was billed: written by the worker's instance, read by the API's.
        self.journal = journal
        self.busy = 1  # answers « runner unavailable » left to give
        self.storage = httpx.AsyncClient(timeout=30)

    # ------------------------------------------------------------ routing
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        host, path = request.url.host, request.url.path
        if f"https://{host}" == CDN:
            mime, data = self.files[path]
            return httpx.Response(200, content=data, headers={"content-type": mime})
        if not request.headers.get("authorization", "").startswith("Key "):
            return _json(401, {"detail": "Authentication is required to access this application."})
        if host == "fal.run":
            return await self._run(path.strip("/"), json.loads(request.content))
        if host == "queue.fal.run":
            return await self._queue(request, path.strip("/"))
        if host == "api.fal.ai":
            return self._platform(request, path)
        return _json(404, {"detail": f"no recording for {host}{path}"})

    # ------------------------------------------------------------ what fal checks
    async def _received(
        self, endpoint: str, payload: Mapping[str, Any]
    ) -> tuple[list[tuple[str, bytes]], httpx.Response | None]:
        """The media of the request, downloaded as fal does; or the refusal."""
        if problems := input_problems(endpoint, dict(payload)):
            return [], _json(422, _detail("value_error", "; ".join(problems)))
        if REFUSED in str(payload.get("prompt", "")):
            message = (
                "The content could not be processed because it contained material flagged by a "
                "content checker."
            )
            return [], _json(422, _detail("content_policy_violation", message, "prompt"))
        got = []
        for name in MEDIA_FIELDS:
            value = payload.get(name)
            for url in [value] if isinstance(value, str) else value or []:
                answer = await self.storage.get(url)
                if answer.status_code != 200:
                    message = f"Failed to download the file ({answer.status_code})."
                    return [], _json(422, _detail("file_download_error", message, name))
                got.append((name, answer.content))
        return got, None

    def _paint(
        self, payload: Mapping[str, Any], got: list[tuple[str, bytes]], index: int
    ) -> tuple[tuple[int, int, int], list[int], dict[str, str]]:
        hashes = [hashlib.sha256(data).hexdigest() for _, data in got]
        spec = hashlib.sha256(json.dumps([payload["prompt"], hashes]).encode()).hexdigest()
        colour = fingerprint_colour(str(payload["prompt"]), hashes[0] if hashes else None, index)
        return (
            colour,
            band_values(index, spec),
            fake_metadata(spec, index, hashes, [], spoken_lines(str(payload["prompt"]))),
        )

    def _keep(self, name: str, mime: str, data: bytes) -> str:
        path = f"/files/recorded/{uuid.uuid4().hex}_{name}"
        self.files[path] = (mime, data)
        return f"{CDN}{path}"

    def _bill(self, request_id: str, endpoint: str, usd: float) -> None:
        if self.journal is None:
            return
        event = {
            "request_id": request_id,
            "endpoint_id": endpoint,
            "timestamp": datetime.now(UTC).isoformat(),
            "cost_total": usd,
        }
        with self.journal.open("a") as file:
            file.write(json.dumps(event) + "\n")

    # ------------------------------------------------------------ images (synchronous)
    async def _frame(self, payload: Mapping[str, Any], got: list[tuple[str, bytes]]) -> Any:
        size = payload.get("image_size")
        if isinstance(size, Mapping):
            return int(size["width"]), int(size["height"])
        ratio = str(payload.get("aspect_ratio") or "auto")
        if ratio != "auto" or not got:
            return frame_1k(NO_RATIO if ratio == "auto" else ratio)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source"
            path.write_bytes(got[0][1])
            info = await self.media.probe(path)
        return info.width, info.height

    async def _run(self, endpoint: str, payload: dict[str, Any]) -> httpx.Response:
        got, refusal = await self._received(endpoint, payload)
        if refusal is not None:
            return refusal
        await asyncio.sleep(self.image_s)
        if endpoint == self.registry.prices.get(HEARING).endpoint:
            return await self._hear(endpoint, got)
        if endpoint.startswith(VOICES):
            return await self._speak(endpoint, payload, got)
        width, height = await self._frame(payload, got)
        count = int(payload.get("num_images") or 1)
        images = []
        for index in range(count):
            colour, band, meta = self._paint(payload, got, index)
            data = await asyncio.to_thread(fingerprint_png, width, height, colour, band, meta)
            images.append(
                {
                    "url": self._keep("output.png", "image/png", data),
                    "content_type": "image/png",
                    "file_name": "output.png",
                    "file_size": len(data),
                    "width": width,
                    "height": height,
                }
            )
        request_id = str(uuid.uuid4())
        body: dict[str, Any] = {"images": images}
        prices = self.registry.prices
        backend = next(
            m.backend_id
            for m in self.registry.of_kind("image")
            if m.backend_id.startswith("fal.") and endpoint.startswith(str(m.model))
        )
        if backend == SAYS_ITS_COST:  # fal says what the call cost
            tokens_in = len(payload["prompt"]) // 4 + 560 * len(got)
            tokens_out = 1120 * count
            usd = round((tokens_in * 1.764 + tokens_out * 35.294 + 180 * 8.823) / 1e6, 6)
            body |= {
                "description": "",
                "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out, "cost": usd},
            }
        elif prices.get(backend).unit == "token":  # billed per token, and not said
            use = prices.expected_tokens(
                backend,
                images_out=count,
                size=(width, height),
                quality=str(payload["quality"]),
                thinking=str(payload["reasoning_effort"]),
                prompt_chars=len(payload["prompt"]),
                images_in=len(got),
            )
            usd = float(prices.quote_tokens(backend, use, with_margin=False).usd)
        else:
            usd = float(prices.quote_units(backend, count).usd)
        self._bill(request_id, endpoint, usd)
        return _json(200, body, **{"x-fal-request-id": request_id})

    # ------------------------------------------------------------ voices (synchronous)
    async def _speak(
        self, endpoint: str, payload: Mapping[str, Any], got: list[tuple[str, bytes]]
    ) -> httpx.Response:
        """A compressed tone, as fal answers with an MP3: its length follows the text, its
        pitch the voice. A cloned clip gives an embedding that names it."""
        request_id = str(uuid.uuid4())
        if endpoint.endswith("/clone-voice/1.7b"):
            clip = hashlib.sha256(got[0][1]).hexdigest()
            url = self._keep("speaker.safetensors", "application/octet-stream", clip.encode())
            return _json(
                200, {"speaker_embedding": {"url": url}}, **{"x-fal-request-id": request_id}
            )
        voice = payload.get("voice") or payload.get("speaker_voice_embedding_file_url")
        if isinstance(voice, str) and voice.startswith(CDN):
            voice = self.files[voice.removeprefix(CDN)][1].decode()
        voice = str(voice or f"{payload.get('prompt')}{request_id}")  # a design: always another
        line = str(payload["text"])
        frequency = fingerprint_frequency(f"{voice}: {line}", 0)
        seconds = max(1.0, len(line) / 15)
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "voice.wav", Path(tmp) / "voice.mp3"
            source.write_bytes(tone_wav(seconds, frequency=frequency, sample_rate=24_000))
            await self.media.transcode_audio(source, target)
            url = self._keep("output.mp3", "audio/mpeg", target.read_bytes())
        backend = next(
            m.backend_id
            for m in self.registry.of_kind("voice")
            if m.secret == "FAL_KEY" and endpoint.startswith(str(m.model))
        )
        self._bill(
            request_id, endpoint, float(self.registry.prices.quote_units(backend, len(line)).usd)
        )
        return _json(
            200,
            {"audio": {"url": url, "content_type": "audio/mpeg", "duration": seconds}},
            **{"x-fal-request-id": request_id},
        )

    # ------------------------------------------------------------ words (synchronous)
    async def _hear(self, endpoint: str, got: list[tuple[str, bytes]]) -> httpx.Response:
        """What a clip of `_film` says it holds, word by word, with the spaces Scribe writes
        between them."""
        with tempfile.TemporaryDirectory() as tmp:
            sound = Path(tmp) / "sound"
            sound.write_bytes(got[0][1])
            words = words_in(await self.media.comment(sound))
            seconds = ((await self.media.probe(sound)).duration_ms or 0) / 1000
        written: list[dict[str, Any]] = []
        for word in words:
            if written:
                space = {"text": " ", "start": written[-1]["end"], "end": word.start_s}
                written.append({**space, "type": "spacing", "speaker_id": "speaker_0"})
            said = {"text": word.text, "start": word.start_s, "end": word.end_s}
            written.append({**said, "type": "word", "speaker_id": "speaker_0"})
        request_id = str(uuid.uuid4())
        minutes = round(seconds) / 60
        usd = float(self.registry.prices.quote_units(HEARING, minutes).usd)
        self._bill(request_id, endpoint, usd)
        body = {
            "text": " ".join(w.text for w in words),
            "language_code": "fra",
            "language_probability": 0.99,
            "words": written,
        }
        return _json(200, body, **{"x-fal-request-id": request_id})

    # ------------------------------------------------------------ videos (the queue)
    async def _queue(self, request: httpx.Request, path: str) -> httpx.Response:
        if request.method == "POST":
            return await self._submit(path, json.loads(request.content))
        parts = path.split("/requests/")
        request_id, _, tail = parts[1].partition("/")
        job = self.jobs.get(request_id)
        if job is None:
            return _json(404, {"detail": "Request not found"})
        waited = (datetime.now(UTC) - job["at"]).total_seconds()
        if tail == "status":
            if waited < self.video_s:
                state = "IN_QUEUE" if waited < self.video_s / 4 else "IN_PROGRESS"
                return _json(200, {"status": state, "request_id": request_id, "logs": None})
            return _json(
                200,
                {
                    "status": "COMPLETED",
                    "request_id": request_id,
                    "metrics": {"inference_time": round(waited, 2)},
                },
            )
        if job["url"] is None:
            payload, got = job["payload"], job["got"]
            sent = [await self._probed(data) for name, data in got if name in VIDEO_FIELDS]
            seconds = [(info.duration_ms or 0) / 1000 for info in sent]
            made = payload["duration"]
            made = seconds[0] if made == "auto" else int(made)
            job["url"] = await self._film(payload, got, made, sent)
            self._bill(request_id, job["endpoint"], self._cost(job, made, seconds))
        return _json(200, {"video": {"url": job["url"], "content_type": "video/mp4"}, "seed": 7})

    def _cost(self, job: Mapping[str, Any], made: float, sent: list[float]) -> float:
        """What fal bills for a clip of this length, made from videos of these lengths."""
        prices, endpoint = self.registry.prices, str(job["endpoint"])
        caps = next(m for m in self.registry if endpoint.startswith(f"{m.model}/"))
        counts = caps.cost_usd_per_s_with_video is not None and bool(sent)
        seconds = made + sum(sent) if counts else made
        if not caps.cost_usd_per_s_at:
            return float(prices.quote_units(caps.backend_id, seconds, with_video=counts).usd)
        quote = prices.quote_video(  # by resolution and by route
            caps.backend_id,
            seconds,
            resolution=str(job["payload"]["resolution"]),
            referenced=endpoint.endswith("/reference-to-video"),
            images=sum(name == "reference_image_urls" for name, _ in job["got"]),
        )
        return float(quote.usd)

    async def _submit(self, endpoint: str, payload: dict[str, Any]) -> httpx.Response:
        if self.busy:
            self.busy -= 1
            return _json(503, _detail("runner_unavailable", "No runner is available."))
        got, refusal = await self._received(endpoint, payload)
        if refusal is not None:
            return refusal
        request_id = str(uuid.uuid4())
        self.jobs[request_id] = {
            "endpoint": endpoint,
            "payload": payload,
            "got": got,
            "at": datetime.now(UTC),
            "url": None,
        }
        base = f"{QUEUE}/{endpoint.rsplit('/', 1)[0]}/requests/{request_id}"
        return _json(
            200,
            {
                "status": "IN_QUEUE",
                "request_id": request_id,
                "response_url": base,
                "status_url": f"{base}/status",
                "cancel_url": f"{base}/cancel",
                "queue_position": 1,
            },
        )

    async def _probed(self, data: bytes) -> MediaInfo:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sent"
            path.write_bytes(data)
            return await self.media.probe(path)

    async def _film(
        self,
        payload: Mapping[str, Any],
        got: list[tuple[str, bytes]],
        seconds: float,
        sent: list[MediaInfo],
    ) -> str:
        """A clip of the length and frame asked (those of the clip received when they are left to
        the model, that of the image it opens on without a ratio), painted like the pictures: 720p,
        or the resolution asked, enlarged from 768p as HeyGen does (1080x1890)."""
        ratio = str(payload.get("aspect_ratio") or "16:9")
        if ratio == "auto" and sent:
            width, height = sent[0].width or 1280, sent[0].height or 720
        else:
            w, h = (int(part) for part in (NO_RATIO if ratio == "auto" else ratio).split(":"))
            if "aspect_ratio" not in payload and got and got[0][0] == "image_url":
                opens_on = await self._probed(got[0][1])
                w, h = opens_on.width or w, opens_on.height or h
            side = FRAME_SIDES.get(str(payload.get("resolution")), 720)
            long_side = round(side * max(w, h) / min(w, h) / 2) * 2
            if side != 720:
                long_side = round(768 * max(w, h) / min(w, h) // 32 * 32 * side / 768 / 2) * 2
            width, height = (long_side, side) if w >= h else (side, long_side)
        colour, band, meta = self._paint(payload, got, 0)
        cells = band_cells(width, height)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clip.mp4"
            await self.media.color_clip(
                path,
                width=width,
                height=height,
                duration_s=seconds,
                fps=24,
                rgb=colour,
                boxes=[(*cell, grey(v)) for v, cell in zip(band, cells, strict=True)],
                comment=meta[TEXT_KEY],
            )
            return self._keep("output.mp4", "video/mp4", path.read_bytes())

    # ------------------------------------------------------------ prices and billing
    def _platform(self, request: httpx.Request, path: str) -> httpx.Response:
        if path.endswith("/models/pricing"):
            prices = []
            for endpoint in request.url.params.get_list("endpoint_id"):
                if endpoint == self.registry.prices.get(HEARING).endpoint:
                    rate = float(self.registry.prices.quote_units(HEARING, 1).usd)
                    prices.append(
                        {
                            "endpoint_id": endpoint,
                            "unit_price": rate,
                            "unit": "minutes",
                            "currency": "USD",
                        }
                    )
                    continue
                caps = next(m for m in self.registry if endpoint.startswith(str(m.model)))
                usd, unit = 1.0, "unit"  # what fal publishes for a model billed per token
                if self.registry.prices.get(caps.backend_id).unit != "token":
                    per = 1000 if caps.cost.unit == "1k_chars" else 1
                    usd = float(self.registry.prices.quote_units(caps.backend_id, per).usd)
                    unit = "1000 characters" if per > 1 else caps.cost.unit
                prices.append(
                    {
                        "endpoint_id": endpoint,
                        "unit_price": usd,
                        "unit": unit,
                        "currency": "USD",
                    }
                )
            return _json(200, {"prices": prices})
        start = datetime.fromisoformat(request.url.params["start"]) - timedelta(seconds=1)
        lines = self.journal.read_text().splitlines() if self.journal else []
        billed = [json.loads(line) for line in lines]
        found = [e for e in billed if datetime.fromisoformat(e["timestamp"]) >= start]
        return _json(200, {"billing_events": found, "next_cursor": None, "has_more": False})


# ------------------------------------------------------------------ Claude
COMPILED_FIELDS = 40  # the API refused a schema of 64 fields (2026-12-23)
THINKING_TOKENS = 1500  # what a model may think before its answer, at a low effort


def answers_by_schema() -> dict[str, tuple[str, type[BaseModel]]]:
    """purpose and model of each structured answer, by the schema sent on the wire: compiled
    (its JSON), or written in the instructions (its text)."""
    from studio_core.agents.showrunner import PanelAnswer, ShowrunnerAnswer
    from studio_core.compiler.comparing import BoardDraft, FilmDraft
    from studio_core.compiler.continuity import SheetDraft
    from studio_core.compiler.lowering import ShotListDraft
    from studio_core.distribution.words import WordsAnswer
    from studio_core.lab import assist, chat
    from studio_core.ledger.lint.linter import LintVerdict
    from studio_core.perception.judge import JudgeAnswer

    known: dict[str, type[BaseModel]] = {
        "production.write_story": ShowrunnerAnswer,
        "production.talk": PanelAnswer,
        "production.lower_story": ShotListDraft,
        "production.write_continuity": SheetDraft,
        "production.check_board": BoardDraft,
        "production.check_film": FilmDraft,
        "production.judge_clip": JudgeAnswer,
        # One schema for every kind of rule: the answer does not depend on it.
        "lint.forbidden_action": LintVerdict,
        "assist.structure_profile": assist.ProfileAnswer,
        "assist.improve_prompt": assist.PromptAnswer,
        "assist.suggest_tags": assist.TagAnswer,
        "assist.voice_brief": assist.VoiceAnswer,
        "assist.voice_dialogue": assist.DialogueAnswer,
        "assist.compare_identity": assist.IdentityAnswer,
        "assist.location_directions": assist.DirectionsAnswer,
        "assist.style_directions": assist.StyleDirectionsAnswer,
        "assist.style_guide": assist.StyleGuideAnswer,
        "assist.rank_concepts": assist.RankingAnswer,
        "chat.lab": chat.ChatAnswer,
        "distribution.texts": WordsAnswer,
    }
    return {
        key: (purpose, model)
        for purpose, model in known.items()
        for key in (json.dumps(strict_schema(model), sort_keys=True), schema_text(model))
    }


def _refused(status: int, kind: str, message: str) -> httpx2.Response:
    error = {"type": kind, "message": message}
    return httpx2.Response(status, json={"type": "error", "error": error})


def recorded_claude(answers: FakeLLM, config: LLMConfig, *, latency_s: float = 0.5) -> AnthropicLLM:
    """The production client (`AnthropicLLM`), its Messages requests answered from `answers`."""
    schemas = answers_by_schema()

    async def handler(request: httpx2.Request) -> httpx2.Response:
        sent = json.loads(request.content)
        if not (request.headers.get("x-api-key") or request.headers.get("authorization")):
            return _refused(401, "authentication_error", "a credential is required")
        system = sent["system"][0]["text"]
        compiled = sent.get("output_config", {}).get("format")
        if compiled is not None:
            if measure(compiled["schema"]).fields > COMPILED_FIELDS:
                return _refused(
                    400,
                    "invalid_request_error",
                    "The compiled grammar is too large, which would cause performance issues. "
                    "Simplify your tool schemas or reduce the number of strict tools.",
                )
            key = json.dumps(compiled["schema"], sort_keys=True)
        else:
            key = system[system.index(OPEN) : system.index(CLOSE) + len(CLOSE)]
        purpose, schema = schemas[key]
        content = sent["messages"][0]["content"]
        call = LLMCall(
            purpose=purpose,
            model=sent["model"],
            system=system,
            prompt=content[-1]["text"],
            max_tokens=sent["max_tokens"],
            images=tuple(
                LLMImage(
                    media_type=c["source"]["media_type"],
                    data=base64.standard_b64decode(c["source"]["data"]),
                )
                for c in content[:-1]
            ),
        )
        await asyncio.sleep(latency_s)
        result = await answers.structured(call, schema)
        text = result.output.model_dump_json()
        if compiled is None:
            text = f"```json\n{text}\n```"
        cut = sent["max_tokens"] < THINKING_TOKENS
        body = {
            "id": f"msg_{uuid.uuid4().hex[:20]}",
            "type": "message",
            "role": "assistant",
            "model": sent["model"],
            "content": [] if cut else [{"type": "text", "text": text}],
            "stop_reason": "max_tokens" if cut else "end_turn",
            "stop_sequence": None,
            "usage": {
                "input_tokens": result.usage.input_tokens,
                "output_tokens": result.usage.output_tokens,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
        }
        return httpx2.Response(200, json=body, headers={"request-id": f"req_{uuid.uuid4().hex}"})

    client = anthropic.AsyncAnthropic(
        api_key="recorded",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicLLM(client, config)
