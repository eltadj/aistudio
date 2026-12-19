"""Fake back ends for tests and the golden episode: no network, no money, deterministic.

Every fake takes the same knobs (docs/plan.md, section 10):

- `latency_s`: sleep before each network-like call;
- `failures`: `FakeFailures(fail_rate=…, error_code=…, retryable=…, script=[…], seed=…)`;
  `script` is consumed first (None = success), then `fail_rate` draws from a seeded RNG;
- a simulated cost: the capability price (or an override) times `cost_factor`.

Media is synthesised to match the request (duration and frame size for video, size for
images), so probes, QC samplers and assembly can run on the outputs.
"""

from __future__ import annotations

import asyncio
import random
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from studio_core.config import MediaConfig
from studio_core.errors import ProviderError
from studio_core.ir.generation import GenerationUnitIR
from studio_core.media.probe import MediaTools
from studio_core.media.synth import color_from, png_size, solid_png, tone_wav
from studio_core.providers.base import (
    OUTPUT_SIZES,
    ErrorCode,
    JobHandle,
    JobState,
    JobStatus,
    ModelCapabilities,
    ProviderRequest,
    ResolvedReferences,
    ResolvedVideo,
    check_image_request,
    check_references,
    check_unit,
    output_size,
    provider_exception,
)
from studio_core.providers.llm import LLMCall, LLMResult, LLMUsage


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


# ---------------------------------------------------------------- video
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

    # ------------------------------------------------------------ pure builders
    def _request(
        self, operation: str, unit_body: Mapping[str, Any], refs: ResolvedReferences
    ) -> ProviderRequest:
        check_references(self.caps, refs)
        body: dict[str, Any] = {
            "model": self.caps.model or self.backend_id,
            "operation": operation,
            **unit_body,
            "references": [
                {"tag": refs.tag(r), "url": r.url, "role": str(r.item.role), "label": r.item.label}
                for r in refs.items
            ],
        }
        rate = self.cost_usd_per_s or 0.0
        return ProviderRequest.of(self.backend_id, body, round(rate * body["duration"], 4))

    @staticmethod
    def _prompt(unit: GenerationUnitIR, refs: ResolvedReferences) -> str:
        lines, start = [], 0.0
        for i, shot in enumerate(unit.shots, start=1):
            end = start + shot.duration_s
            cast = " ".join(
                f"{p.entity.slug.title()} {refs.tags_for(p.entity)}".strip()
                for p in shot.placements
            )
            lines.append(
                f"Shot {i}, {start:g}-{end:g}s: {shot.camera.framing.value}. {shot.description}"
                + (f" {cast}." if cast else "")
            )
            start = end
        return "\n".join(lines)

    def build_generate(self, unit: GenerationUnitIR, refs: ResolvedReferences) -> ProviderRequest:
        check_unit(self.caps, unit.duration_s, unit.aspect)
        return self._request(
            "generate",
            {
                "unit_id": unit.unit_id,
                "prompt": self._prompt(unit, refs),
                "duration": unit.duration_s,
                "ratio": unit.aspect,
            },
            refs,
        )

    def build_edit(
        self, source: ResolvedVideo, instruction: str, refs: ResolvedReferences
    ) -> ProviderRequest:
        if not self.caps.supports.edit:
            raise provider_exception(ErrorCode.INVALID, f"{self.backend_id} cannot edit")
        duration = round(source.duration_s)
        ratio = next(
            (
                r
                for r, size in OUTPUT_SIZES[self.caps.resolution or "720p"].items()
                if size == (source.width, source.height)
            ),
            "9:16",
        )
        check_unit(self.caps, duration, ratio)
        return self._request(
            "edit",
            {
                "prompt": instruction,
                "source_video": source.url,
                "duration": duration,
                "ratio": ratio,
            },
            refs,
        )

    def build_continue(
        self, previous: ResolvedVideo, unit: GenerationUnitIR, refs: ResolvedReferences
    ) -> ProviderRequest:
        if not self.caps.supports.continue_:
            raise provider_exception(ErrorCode.INVALID, f"{self.backend_id} cannot continue")
        check_unit(self.caps, unit.duration_s, unit.aspect)
        return self._request(
            "continue",
            {
                "unit_id": unit.unit_id,
                "prompt": self._prompt(unit, refs),
                "previous_video": previous.url,
                "duration": unit.duration_s,
                "ratio": unit.aspect,
            },
            refs,
        )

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
        await _latency(self.latency_s)
        job = self._job(handle)
        if job.state is not JobState.COMPLETED:
            raise ProviderError(f"job {handle.provider_job_id} is {job.state}, not completed")
        body = job.request.body
        width, height = output_size(body["ratio"], self.caps.resolution)
        rgb = color_from(job.request.request_hash)
        fps = self.caps.fps or 24
        cached = self.cache_dir / (
            f"{width}x{height}-{body['duration']}s-{fps}-{''.join(f'{c:02x}' for c in rgb)}.mp4"
        )
        if not cached.exists():
            await asyncio.to_thread(self.cache_dir.mkdir, parents=True, exist_ok=True)
            tmp = cached.with_suffix(f".{handle.provider_job_id}.tmp.mp4")
            await self.media.color_clip(
                tmp, width=width, height=height, duration_s=body["duration"], fps=fps, rgb=rgb
            )
            await asyncio.to_thread(tmp.replace, cached)
        await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copyfile, cached, dest)
        return dest

    def cost_of(self, handle: JobHandle) -> float:
        """What the job would be billed: nothing for a failure, estimate x cost_factor else."""
        job = self._job(handle)
        if job.state is JobState.FAILED or job.error is not None:
            return 0.0
        return round(job.request.estimated_cost_usd * self.cost_factor, 4)


# ---------------------------------------------------------------- image
class FakeImageBackend:
    """Implements ImageBackend. Writes solid-colour PNGs of the requested size."""

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        latency_s: float = 0.0,
        failures: FakeFailures | None = None,
        cost_usd_per_image: float | None = None,
        cost_factor: float = 1.0,
        out_dir: Path | None = None,
    ) -> None:
        self.caps = caps
        self.backend_id = caps.backend_id
        self.latency_s = latency_s
        self.failures = failures or _no_failures()
        self.cost_usd_per_image = (
            caps.cost_usd_per_image if cost_usd_per_image is None else cost_usd_per_image
        )
        self.cost_factor = cost_factor
        self.out_dir = out_dir or Path(tempfile.mkdtemp(prefix="studio-fake-images-"))
        self.calls: list[dict[str, Any]] = []
        self.spent_usd = 0.0

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    def estimate(self, n: int) -> float:
        return round((self.cost_usd_per_image or 0.0) * n, 4)

    async def _write(self, seed: str, n: int, width: int, height: int) -> list[Path]:
        await asyncio.to_thread(self.out_dir.mkdir, parents=True, exist_ok=True)
        paths = []
        for i in range(n):
            index = len(list(self.out_dir.glob("*.png"))) + 1
            path = self.out_dir / f"fake-{index:04d}.png"
            data = solid_png(width, height, color_from(f"{seed}:{i}"))
            await asyncio.to_thread(path.write_bytes, data)
            paths.append(path)
        self.spent_usd = round(self.spent_usd + self.estimate(n) * self.cost_factor, 4)
        return paths

    async def _call(self, kind: str, **details: Any) -> None:
        await _latency(self.latency_s)
        self.calls.append({"kind": kind, **details})
        error = self.failures.draw()
        if error is not None:
            raise self.failures.exception(error, kind)

    async def generate(
        self, prompt: str, refs: ResolvedReferences, n: int, size: str
    ) -> list[Path]:
        width, height = check_image_request(self.caps, refs, n, size)
        await self._call("generate", prompt=prompt, n=n, size=size, refs=len(refs.items))
        return await self._write(prompt, n, width, height)

    async def edit(self, image: Path, instruction: str, refs: ResolvedReferences) -> list[Path]:
        check_references(self.caps, refs)
        data = await asyncio.to_thread(image.read_bytes)
        width, height = png_size(data) or (1024, 1024)
        await self._call("edit", image=str(image), instruction=instruction, refs=len(refs.items))
        return await self._write(f"{image.name}:{instruction}", 1, width, height)


# ---------------------------------------------------------------- audio helper
def fake_voice_wav(text: str, *, chars_per_s: float = 15.0) -> bytes:
    """A tone whose length follows the text, for fake voices (M3-07)."""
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
        data = answer.model_dump() if isinstance(answer, BaseModel) else dict(answer)
        output = schema.model_validate(data)
        usage = LLMUsage(input_tokens=len(call.prompt) // 4, output_tokens=len(str(data)) // 4)
        cost = round((usage.input_tokens + usage.output_tokens) / 1000 * self.usd_per_1k_tokens, 6)
        self.spent_usd = round(self.spent_usd + cost, 6)
        return LLMResult(
            output=output, model=call.model, usage=usage, request_id="fake", cost_usd=cost
        )
