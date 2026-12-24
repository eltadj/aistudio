"""Fake back ends for tests and the golden episode: no network, no money, deterministic.

Every fake takes the same knobs (docs/plan.md, section 10):

- `latency_s`: sleep before each network-like call;
- `failures`: `FakeFailures(fail_rate=…, error_code=…, retryable=…, script=[…], seed=…)`;
  `script` is consumed first (None = success), then `fail_rate` draws from a seeded RNG;
- a simulated cost: the capability price (or an override) times `cost_factor`.

Back ends build from a `GenerationSpec` (ADR 0004). Media is synthesised to match the spec
(duration and frame for video, size and count for images, tones for voices), so probes, QC
samplers and assembly can run on the outputs, and it carries the fingerprint of section 19
(`studio_core.media.fingerprint`): background colour from the prompt, the first reference and
the output index; a band with the index and the spec hash; the received references.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import re
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from studio_core.assets.embeddings import FingerprintEmbedder
from studio_core.config import MediaConfig
from studio_core.errors import MediaError, ProviderError
from studio_core.ir.lab import GenerationSpec
from studio_core.media.fingerprint import (
    RGB,
    TEXT_KEY,
    band_cells,
    band_values,
    fake_metadata,
    fingerprint_colour,
    fingerprint_frequency,
    fingerprint_png,
    fingerprint_text,
    grey,
    with_png_text,
)
from studio_core.media.probe import MediaTools
from studio_core.media.synth import tone_wav, voice_comment
from studio_core.providers.base import (
    ErrorCode,
    JobHandle,
    JobState,
    JobStatus,
    ModelCapabilities,
    ProviderRequest,
    ResolvedImage,
    ResolvedReferences,
    check_spec,
    image_params,
    output_size,
    parse_size,
    provider_exception,
    spec_hash,
    video_params,
)
from studio_core.providers.fal_gpt_image import (
    DEFAULT_QUALITY,
    DEFAULT_RATIO,
    DEFAULT_RESOLUTION,
    frame,
    keep_size,
)
from studio_core.providers.llm import LLMCall, LLMResult, LLMUsage, parse_answer

# Bumped when MediaTools.color_clip encodes differently, so cached fake clips are remade.
CLIP_FORMAT = "bt709-1"
# How the characters of a fake clip speak: steadily, a little after their shot starts.
SPEECH_CHARS_PER_S = 15.0
SPEECH_LEAD_S = 0.2


# ---------------------------------------------------------------- shared knobs
@dataclass
class FakeFailures:
    fail_rate: float = 0.0
    error_code: ErrorCode = ErrorCode.UNKNOWN
    retryable: bool = False
    script: list[ErrorCode | None] = field(default_factory=list)
    seed: int = 0

    def __post_init__(self) -> None:
        if not 0 <= self.fail_rate <= 1:
            raise ValueError("fail_rate must be between 0 and 1")
        self._script = list(self.script)
        self._rng = random.Random(self.seed)

    def draw(self) -> ErrorCode | None:
        """The error of the next call, or None for a success."""
        if self._script:
            return self._script.pop(0)
        return self.error_code if self._rng.random() < self.fail_rate else None

    def exception(self, code: ErrorCode, what: str) -> Exception:
        return provider_exception(code, f"fake failure: {what} ({code})", retryable=self.retryable)


def _no_failures() -> FakeFailures:
    return FakeFailures()


async def _latency(seconds: float) -> None:
    if seconds > 0:
        await asyncio.sleep(seconds)


# ---------------------------------------------------------------- request bodies
def _wire_references(refs: ResolvedReferences) -> list[dict[str, Any]]:
    return [
        {
            "tag": refs.tag(r),
            "url": r.url,
            "sha256": r.item.sha256,
            "role": str(r.item.role),
            "label": r.item.label,
        }
        for r in refs.items
    ]


def _body(spec: GenerationSpec, refs: ResolvedReferences, model: str) -> dict[str, Any]:
    """What a fake "sends": everything the spec asked for, with the resolved URLs."""
    body: dict[str, Any] = {
        "model": model,
        "operation": spec.operator,
        "prompt": spec.prompt,
        "references": _wire_references(refs),
        "spec_hash": spec_hash(spec),
    }
    if spec.instruction:
        body["instruction"] = spec.instruction
    if refs.source is not None:
        body["source"] = {"url": refs.source.url, "sha256": refs.source.sha256}
    if spec.region is not None:
        body["region"] = spec.region.model_dump(mode="json", exclude={"ir_version"})
    if refs.mask is not None:
        body["mask"] = refs.mask.url
    return body


@dataclass(frozen=True)
class Paint:
    """The fingerprint of output `index` of a fake request (docs/plan.md, section 19)."""

    colour: RGB
    band: list[int]
    metadata: dict[str, str]

    @classmethod
    def of(cls, body: Mapping[str, Any], index: int) -> Paint:
        references = [r["sha256"] for r in body["references"]]
        roles = [str(r.get("role", "")) for r in body["references"]]
        text = fingerprint_text(body["prompt"], body.get("instruction", ""))
        return cls(
            colour=fingerprint_colour(text, references[0] if references else None, index),
            band=band_values(index, body["spec_hash"]),
            metadata=fake_metadata(
                body["spec_hash"], index, references, roles, spoken_lines(body["prompt"])
            ),
        )


_SHOT = re.compile(r"^Shot \d+, ([\d.]+)-([\d.]+)s:")
_LINE = re.compile(r'^([^:,"]+)(?:, [^:"]*)?: "(.+)"$')


def spoken_lines(prompt: str) -> list[dict[str, object]]:
    """The lines a video prompt asks for (`compiler/dialects`), where a fake clip says them: one
    after the other in their shot, at a steady pace, a little after it starts."""
    said: list[dict[str, object]] = []
    at = till = 0.0
    for row in prompt.splitlines():
        if shot := _SHOT.match(row):
            at, till = float(shot[1]) + SPEECH_LEAD_S, float(shot[2])
        elif line := _LINE.match(row.strip()):
            text = " ".join(re.sub(r"\[[^\]]*\]", " ", line[2]).split())
            end = min(at + len(text) / SPEECH_CHARS_PER_S, till)
            if text and end > at:
                said.append(
                    {
                        "speaker": line[1].strip(),
                        "text": text,
                        "start": round(at, 3),
                        "end": round(end, 3),
                    }
                )
                at = end + SPEECH_LEAD_S
    return said


# ---------------------------------------------------------------- video
class FakeStills(MediaTools):
    """An image read in a fake clip is of whoever the clip is: it keeps what the clip says of
    its references, for the `FingerprintEmbedder`, as the images of the fakes do."""

    async def frame(self, src: Path, dst: Path, *, at_s: float) -> Path:
        await super().frame(src, dst, at_s=at_s)
        said = await self.comment(src)
        if said and '"spec_hash"' in said:
            image = await asyncio.to_thread(dst.read_bytes)
            await asyncio.to_thread(dst.write_bytes, with_png_text(image, {TEXT_KEY: said}))
        return dst


@dataclass
class _Job:
    request: ProviderRequest
    error: ErrorCode | None
    polls: int = 0
    state: JobState = JobState.QUEUED


class FakeVideoBackend:
    """Implements VideoBackend. Jobs stay queued/running for `polls_until_done` polls."""

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        latency_s: float = 0.0,
        failures: FakeFailures | None = None,
        fail_at: Literal["submit", "poll"] = "poll",
        polls_until_done: int = 1,
        cost_usd_per_s: float | None = None,
        cost_factor: float = 1.0,
        media: MediaTools | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        if polls_until_done < 1:
            raise ValueError("polls_until_done must be at least 1")
        self.caps = caps
        self.backend_id = caps.backend_id
        self.latency_s = latency_s
        self.failures = failures or _no_failures()
        self.fail_at = fail_at
        self.polls_until_done = polls_until_done
        self.cost_usd_per_s = caps.cost_usd_per_s if cost_usd_per_s is None else cost_usd_per_s
        self.cost_factor = cost_factor
        self.media = media or MediaTools(MediaConfig())
        self.cache_dir = cache_dir or Path(tempfile.gettempdir()) / "studio-fake-media"
        self.jobs: dict[str, _Job] = {}
        self.submitted: list[ProviderRequest] = []

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    # ------------------------------------------------------------ pure builder
    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """generate, edit or continue, checked against the capabilities."""
        check_spec(self.caps, spec, refs)
        duration, ratio = video_params(self.caps, spec, refs)
        body = _body(spec, refs, self.caps.model or self.backend_id)
        body.update(duration=duration, ratio=ratio)
        rate = self.cost_usd_per_s or 0.0
        return ProviderRequest.of(self.backend_id, body, round(rate * duration, 4))

    # ------------------------------------------------------------ network-like calls
    async def submit(self, req: ProviderRequest) -> JobHandle:
        await _latency(self.latency_s)
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        error = self.failures.draw()
        if error is not None and self.fail_at == "submit":
            raise self.failures.exception(error, "submit")
        job_id = f"fake-{len(self.jobs) + 1:04d}-{req.request_hash[:8]}"
        self.jobs[job_id] = _Job(request=req, error=error)
        self.submitted.append(req)
        return JobHandle(
            backend_id=self.backend_id, provider_job_id=job_id, submitted_at=datetime.now(UTC)
        )

    def _job(self, handle: JobHandle) -> _Job:
        try:
            return self.jobs[handle.provider_job_id]
        except KeyError:
            raise provider_exception(
                ErrorCode.INVALID, f"unknown job {handle.provider_job_id}"
            ) from None

    async def poll(self, handle: JobHandle) -> JobStatus:
        await _latency(self.latency_s)
        job = self._job(handle)
        job.polls += 1
        if job.polls < self.polls_until_done:
            job.state = JobState.QUEUED if job.polls == 1 else JobState.RUNNING
            return JobStatus(state=job.state, raw={"polls": job.polls})
        if job.error is not None:
            job.state = JobState.FAILED
            return JobStatus(
                state=JobState.FAILED,
                error_code=job.error,
                error_message=f"fake failure ({job.error})",
                retryable=self.failures.retryable and job.error is not ErrorCode.CONTENT_POLICY,
                raw={"polls": job.polls},
            )
        job.state = JobState.COMPLETED
        return JobStatus(state=JobState.COMPLETED, raw={"polls": job.polls})

    async def download(self, handle: JobHandle, dest: Path) -> Path:
        """An MP4 of the requested frame and length, painted with the fingerprint of output 0;
        the received references go into the `comment` metadata."""
        await _latency(self.latency_s)
        job = self._job(handle)
        if job.state is not JobState.COMPLETED:
            raise ProviderError(f"job {handle.provider_job_id} is {job.state}, not completed")
        body = job.request.body
        width, height = output_size(body["ratio"], self.caps.resolution)
        fps = self.caps.fps or 24
        paint = Paint.of(body, 0)
        boxes = [
            (x, y, w, h, grey(v))
            for v, (x, y, w, h) in zip(paint.band, band_cells(width, height), strict=True)
        ]
        comment = await self._as_said(body, paint.metadata[TEXT_KEY])
        comment = await self._as_drawn(body, comment)
        key = hashlib.sha256(
            json.dumps(
                [CLIP_FORMAT, width, height, body["duration"], fps, paint.colour, comment]
            ).encode()
        ).hexdigest()[:20]
        cached = self.cache_dir / f"{width}x{height}-{body['duration']}s-{key}.mp4"
        if not cached.exists():
            await asyncio.to_thread(self.cache_dir.mkdir, parents=True, exist_ok=True)
            tmp = cached.with_suffix(f".{handle.provider_job_id}.tmp.mp4")
            await self.media.color_clip(
                tmp,
                width=width,
                height=height,
                duration_s=body["duration"],
                fps=fps,
                rgb=paint.colour,
                boxes=boxes,
                comment=comment,
            )
            await asyncio.to_thread(tmp.replace, cached)
        await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copyfile, cached, dest)
        return dest

    async def _as_said(self, body: Mapping[str, Any], comment: str) -> str:
        """A changed clip keeps its words, as the models leave the sound alone: what its source
        says it holds is read there, when it is in a store of this machine."""
        url = str(body.get("source", {}).get("url", ""))
        if body["operation"] != "edit" or urlsplit(url).hostname not in ("localhost", "127.0.0.1"):
            return comment
        try:
            before = json.loads(await self.media.comment(url) or "{}")
        except (MediaError, json.JSONDecodeError):
            return comment
        said = before.get("said")
        return json.dumps(json.loads(comment) | {"said": said}) if said else comment

    async def _as_drawn(self, body: Mapping[str, Any], comment: str) -> str:
        """A clip that starts from one image and nothing else to look at (voices aside) shows who
        that image shows: read in the image, when it is in a store of this machine."""
        seen = [r for r in body["references"] if r["role"] != "voice"]
        if len(seen) != 1 or seen[0]["role"] != "keyframe":
            return comment
        url = str(seen[0]["url"])
        if urlsplit(url).hostname not in ("localhost", "127.0.0.1"):
            return comment
        async with httpx.AsyncClient(trust_env=False) as client:
            found = await client.get(url)
        who = FingerprintEmbedder.identity(found.content) if found.is_success else None
        return json.dumps(json.loads(comment) | {"of": who}) if who else comment

    def cost_of(self, handle: JobHandle) -> float:
        """What the job would be billed: nothing for a failure, estimate x cost_factor else."""
        job = self._job(handle)
        if job.state is JobState.FAILED or job.error is not None:
            return 0.0
        return round(job.request.estimated_cost_usd * self.cost_factor, 4)


# ---------------------------------------------------------------- image
class FakeImageBackend:
    """Implements ImageBackend. Writes fingerprinted PNGs of the requested size and count."""

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        latency_s: float = 0.0,
        failures: FakeFailures | None = None,
        cost_usd_per_image: float | None = None,
        cost_factor: float = 1.0,
    ) -> None:
        self.caps = caps
        self.backend_id = caps.backend_id
        self.latency_s = latency_s
        self.failures = failures or _no_failures()
        self.cost_usd_per_image = (
            caps.cost_usd_per_image if cost_usd_per_image is None else cost_usd_per_image
        )
        self.cost_factor = cost_factor
        self.calls: list[ProviderRequest] = []
        self.spent_usd = 0.0

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """generate, edit or variation, checked against the capabilities."""
        check_spec(self.caps, spec, refs)
        width, height = image_params(self.caps, spec, refs)
        body = _body(spec, refs, self.caps.model or self.backend_id)
        body.update(size=f"{width}x{height}", n=spec.n_outputs)
        price = self.cost_usd_per_image or 0.0
        return ProviderRequest.of(self.backend_id, body, round(price * spec.n_outputs, 4))

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]:
        await _latency(self.latency_s)
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        self.calls.append(req)
        error = self.failures.draw()
        if error is not None:
            raise self.failures.exception(error, str(req.body["operation"]))
        width, height = parse_size(req.body["size"])
        await asyncio.to_thread(dest_dir.mkdir, parents=True, exist_ok=True)
        paths = []
        for index in range(req.body["n"]):
            paint = Paint.of(req.body, index)
            data = fingerprint_png(width, height, paint.colour, paint.band, paint.metadata)
            path = dest_dir / f"{req.request_hash[:16]}-{index + 1:02d}.png"
            await asyncio.to_thread(path.write_bytes, data)
            paths.append(path)
        self.spent_usd = round(self.spent_usd + self.cost_of(req), 4)
        return paths

    def cost_of(self, req: ProviderRequest) -> float:
        return round(req.estimated_cost_usd * self.cost_factor, 4)


class FakeFramedImageBackend(FakeImageBackend):
    """The same, framed by `ratio` and `resolution` and working at a `quality`, as GPT Image
    2.6 does: the second image model of the tests, to pick and to leave (ST-35)."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        check_spec(self.caps, spec, refs)
        params = spec.params
        if spec.operator != "generate" and isinstance(refs.source, ResolvedImage):
            width, height = keep_size(refs.source.width, refs.source.height)
        else:
            width, height = frame(
                str(params.get("ratio") or DEFAULT_RATIO),
                str(params.get("resolution") or DEFAULT_RESOLUTION),
            )
        body = _body(spec, refs, self.caps.model or self.backend_id)
        body.update(
            size=f"{width}x{height}",
            n=spec.n_outputs,
            quality=str(params.get("quality") or DEFAULT_QUALITY),
        )
        price = self.cost_usd_per_image or 0.0
        return ProviderRequest.of(self.backend_id, body, round(price * spec.n_outputs, 4))


# ---------------------------------------------------------------- audio
FAKE_SAMPLE_RATE = 24000  # as the PCM asked from ElevenLabs


class FakeAudioBackend:
    """Implements AudioBackend: tts (one WAV) and voice_design (N previews).

    Outputs are sine tones: frequency from the spec text and the output index
    (`fingerprint_frequency`), duration from the spoken text (`chars_per_s`). The WAV comment
    names the voice, as the ElevenLabs adapter does (`voice_id` for speech, a
    `generated_voice_id` per preview), and echoes the spec hash, index and references."""

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        latency_s: float = 0.0,
        failures: FakeFailures | None = None,
        cost_usd_per_1k_chars: float | None = None,
        cost_factor: float = 1.0,
        chars_per_s: float = 15.0,
    ) -> None:
        self.caps = caps
        self.backend_id = caps.backend_id
        self.latency_s = latency_s
        self.failures = failures or _no_failures()
        self.cost_usd_per_1k_chars = (
            caps.cost_usd_per_1k_chars if cost_usd_per_1k_chars is None else cost_usd_per_1k_chars
        )
        self.cost_factor = cost_factor
        self.chars_per_s = chars_per_s
        self.calls: list[ProviderRequest] = []
        self.spent_usd = 0.0

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """tts (a ready voice, `params.voice_id`, or the clip of one, an audio reference) or
        voice_design (`params.text`, the preview line)."""
        check_spec(self.caps, spec, refs)
        body = _body(spec, refs, self.caps.model or self.backend_id)
        if spec.operator == "tts":
            voice_id = spec.params.get("voice_id")
            clips = [r.item.sha256 for r in refs.items if r.item.media == "audio"]
            if not clips and (not isinstance(voice_id, str) or not voice_id):
                raise provider_exception(ErrorCode.INVALID, "params.voice_id is required")
            if spec.n_outputs != 1:
                raise provider_exception(ErrorCode.INVALID, "tts makes one output per request")
            voice = {"clip_sha256": clips[0]} if clips else {"voice_id": voice_id}
            body.update(voice=voice, spoken=spec.prompt, n=1)
        else:
            line = spec.params.get("text")
            body.update(spoken=line if isinstance(line, str) else spec.prompt, n=spec.n_outputs)
        price = self.cost_usd_per_1k_chars or 0.0
        cost = round(price * len(body["spoken"]) / 1000, 4)
        return ProviderRequest.of(self.backend_id, body, cost)

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]:
        await _latency(self.latency_s)
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        self.calls.append(req)
        error = self.failures.draw()
        if error is not None:
            raise self.failures.exception(error, str(req.body["operation"]))
        body = req.body
        text = fingerprint_text(body["prompt"], body.get("instruction", ""))
        if body["operation"] == "tts":  # each voice has its own tone for the same line
            text = f"{next(iter(body['voice'].values()))}: {text}"
        references = [r["sha256"] for r in body["references"]]
        duration = max(0.5, len(body["spoken"]) / self.chars_per_s)
        await asyncio.to_thread(dest_dir.mkdir, parents=True, exist_ok=True)
        paths = []
        for index in range(body["n"]):
            echo = json.loads(fake_metadata(body["spec_hash"], index, references)[TEXT_KEY])
            voice = (
                dict(body["voice"])
                if body["operation"] == "tts"
                else {"generated_voice_id": f"fake{body['spec_hash'][:12]}{index + 1:02d}"}
            )
            data = tone_wav(
                duration,
                frequency=fingerprint_frequency(text, index),
                sample_rate=FAKE_SAMPLE_RATE,
                comment=voice_comment("fake", **voice, text=body["spoken"], **{TEXT_KEY: echo}),
            )
            path = dest_dir / f"{req.request_hash[:16]}-{index + 1:02d}.wav"
            await asyncio.to_thread(path.write_bytes, data)
            paths.append(path)
        self.spent_usd = round(self.spent_usd + self.cost_of(req), 4)
        return paths

    def cost_of(self, req: ProviderRequest) -> float:
        return round(req.estimated_cost_usd * self.cost_factor, 4)


def fake_voice_wav(text: str, *, chars_per_s: float = 15.0) -> bytes:
    """A tone whose length follows the text (kept for callers outside a spec)."""
    return tone_wav(max(0.5, len(text) / chars_per_s), frequency=220 + (len(text) % 9) * 40)


# ---------------------------------------------------------------- LLM
Answer = BaseModel | Mapping[str, Any]
Responder = Callable[[LLMCall], Answer | None]


class FakeLLM:
    """Scripted LLM. Responders are tried in order; the first non-None answer wins.

    llm = FakeLLM().on(purpose="lint.forbidden_action", contains=["Gus", "grimpe"],
                       respond={"violated": True, "evidence": "Gus grimpe", "confidence": 0.9})

    `latency_s`, `failures` and `usd_per_1k_tokens` simulate a slow, flaky or billed model.
    """

    def __init__(
        self,
        *responders: Responder,
        default: Answer | None = None,
        latency_s: float = 0.0,
        failures: FakeFailures | None = None,
        usd_per_1k_tokens: float = 0.0,
    ) -> None:
        self.responders: list[Responder] = list(responders)
        self.default = default
        self.latency_s = latency_s
        self.failures = failures or _no_failures()
        self.usd_per_1k_tokens = usd_per_1k_tokens
        self.calls: list[LLMCall] = []
        self.spent_usd = 0.0

    def on(
        self,
        *,
        respond: Answer | Callable[[LLMCall], Answer],
        purpose: str | None = None,
        contains: str | Sequence[str] = (),
    ) -> FakeLLM:
        needles = [contains] if isinstance(contains, str) else list(contains)

        def responder(call: LLMCall) -> Answer | None:
            if purpose is not None and call.purpose != purpose:
                return None
            text = call.prompt.lower()
            if not all(n.lower() in text for n in needles):
                return None
            return respond(call) if callable(respond) else respond

        self.responders.append(responder)
        return self

    def calls_for(self, purpose: str) -> list[LLMCall]:
        return [c for c in self.calls if c.purpose == purpose]

    async def structured[T: BaseModel](self, call: LLMCall, schema: type[T]) -> LLMResult[T]:
        await _latency(self.latency_s)
        self.calls.append(call)
        error = self.failures.draw()
        if error is not None:
            raise self.failures.exception(error, f"llm {call.purpose}")
        answer = next((a for r in self.responders if (a := r(call)) is not None), self.default)
        if answer is None:
            raise ProviderError(
                f"FakeLLM has no scripted answer for purpose '{call.purpose}'", retryable=False
            )
        data = answer.model_dump(mode="json") if isinstance(answer, BaseModel) else dict(answer)
        text = json.dumps(data, ensure_ascii=False, default=str)
        usage = LLMUsage(
            input_tokens=(len(call.system) + len(call.prompt)) // 4 + 400 * len(call.images),
            output_tokens=len(text) // 4,
        )
        cost = round((usage.input_tokens + usage.output_tokens) / 1000 * self.usd_per_1k_tokens, 6)
        self.spent_usd = round(self.spent_usd + cost, 6)
        output = parse_answer(
            text, schema, model=call.model, usage=usage, cost_usd=cost, request_id="fake"
        )
        return LLMResult(
            output=output, model=call.model, usage=usage, request_id="fake", cost_usd=cost
        )
