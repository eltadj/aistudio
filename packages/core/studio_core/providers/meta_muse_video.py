"""Muse Video 2 through the Meta Model API (docs/plan.md, section 10).

    POST /v1/videos              JSON body, answers at once with status "queued"
    GET  /v1/videos/{id}         poll every 10-20 s until "completed" or "failed"
    GET  /v1/videos/{id}/content MP4 (H.264, 24 fps, AAC), deleted after 30 days

`build(spec, refs)` turns a GenerationSpec into the exact JSON body (ADR 0004):

- generate: the spec's prompt, its references as reference_images / _videos / _audios;
- edit: the source clip goes first in reference_videos (it is @Video1, so the other video
  tags of the text shift by one); a region becomes a textual constraint (no mask support);
- continue: the source clip is `previous_video`; the output holds only the new clip.

Prompt tags (@Image1, @Video1, @Audio1) are case-sensitive and numbered per media in array
order; a tag with no matching media is refused here, before anything is sent. Input videos
must already be normalised (exact output size, 24 fps, no rotation, 4 s or more): see
`normalize_input_video`.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from studio_core.errors import ConfigError, ProviderError, StudioError
from studio_core.ir.lab import GenerationSpec, Region
from studio_core.logging import get_logger
from studio_core.media.probe import MediaTools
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
    check_references,
    check_spec,
    code_from_http,
    output_size,
    provider_exception,
    video_params,
)

DEFAULT_BASE_URL = "https://api.meta.ai/v1"
TAG = re.compile(r"@(Image|Video|Audio)(\d+)\b")
_ARRAYS = {"Image": "reference_images", "Video": "reference_videos", "Audio": "reference_audios"}

_STATES = {
    "queued": JobState.QUEUED,
    "pending": JobState.QUEUED,
    "in_progress": JobState.RUNNING,
    "running": JobState.RUNNING,
    "processing": JobState.RUNNING,
    "completed": JobState.COMPLETED,
    "succeeded": JobState.COMPLETED,
    "failed": JobState.FAILED,
    "cancelled": JobState.FAILED,
    "expired": JobState.FAILED,
}
_CODES = {
    "content_policy_violation": ErrorCode.CONTENT_POLICY,
    "service_overloaded": ErrorCode.OVERLOADED,
    "rate_limit_exceeded": ErrorCode.RATE_LIMITED,
    "invalid_request_error": ErrorCode.INVALID,
    "invalid_request": ErrorCode.INVALID,
}

log = get_logger("providers.meta_muse_video")


def safety_identifier_for(user: str) -> str:
    """Stable, non-reversible id sent as `safety_identifier`: never the e-mail itself."""
    return hashlib.sha256(f"studio:{user.strip().lower()}".encode()).hexdigest()[:32]


def check_prompt_tags(body: Mapping[str, Any]) -> None:
    """Every @ImageN / @VideoN / @AudioN in the prompt must have its N-th media."""
    for kind, number in TAG.findall(str(body.get("prompt", ""))):
        available = len(body.get(_ARRAYS[kind]) or [])
        if not 1 <= int(number) <= available:
            raise provider_exception(
                ErrorCode.INVALID,
                f"prompt tag @{kind}{number} has no media ({available} {kind.lower()}(s) sent)",
            )


def region_hint(region: Region | None) -> str:
    """A region as words: Muse Video takes no mask, so the edit is constrained in the text."""
    if region is None:
        return ""
    parts = []
    if region.box is not None:
        x, y, w, h = (round(v * 100) for v in region.box)
        parts.append(
            f"Change only the area {x}% from the left and {y}% from the top, "
            f"{w}% wide and {h}% high."
        )
    if region.t_start_ms is not None and region.t_end_ms is not None:
        parts.append(f"Change only {region.t_start_ms / 1000:g}-{region.t_end_ms / 1000:g}s.")
    return " ".join(parts) + " Keep everything else identical." if parts else ""


def _shift_video_tags(text: str, by: int) -> str:
    return TAG.sub(
        lambda m: f"@Video{int(m.group(2)) + by}" if m.group(1) == "Video" else m.group(0), text
    )


def _error_payload(payload: Any) -> tuple[str | None, str | None, bool | None]:
    error = payload.get("error") if isinstance(payload, Mapping) else None
    if isinstance(error, Mapping):
        retryable = error.get("retryable")
        return (
            error.get("code") or error.get("type"),
            error.get("message"),
            retryable if isinstance(retryable, bool) else None,
        )
    if isinstance(error, str):
        return None, error, None
    return None, None, None


async def normalize_input_video(
    media: MediaTools, src: Path, dst: Path, *, ratio: str, fps: int = 24
) -> Path:
    """Re-encode a clip so Muse Video accepts it as an input (exact frame, 24 fps, no
    rotation): scale to fit, pad, force the frame rate, clear the rotation flag."""
    width, height = output_size(ratio)
    return await media.normalize_video(src, dst, width=width, height=height, fps=fps)


class MetaMuseVideoBackend:
    """Implements VideoBackend for `meta.muse-video-2`."""

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        api_key: str | SecretStr | None,
        base_url: str = DEFAULT_BASE_URL,
        safety_identifier: str | None = None,
        client: httpx.AsyncClient | None = None,
        http_timeout_s: float = 60.0,
    ) -> None:
        secret = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not secret:
            raise ConfigError(f"{caps.backend_id}: META_MODEL_API_KEY is not set")
        if caps.model is None:
            raise ConfigError(f"{caps.backend_id}: capabilities name no model")
        self.caps = caps
        self.backend_id = caps.backend_id
        self.base_url = base_url.rstrip("/")
        self.safety_identifier = safety_identifier
        self._headers = {"Authorization": f"Bearer {secret}"}
        self._client = client or httpx.AsyncClient(timeout=http_timeout_s)

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    async def aclose(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------ pure builders
    def check_input_video(self, video: ResolvedVideo) -> None:
        """Refuse a source clip the API would reject (normalise it first)."""
        sizes = OUTPUT_SIZES[self.caps.resolution or "720p"]
        allowed = {sizes[r] for r in self.caps.ratios if r in sizes}
        if (video.width, video.height) not in allowed:
            raise provider_exception(
                ErrorCode.INVALID,
                f"input video is {video.width}x{video.height}, not an output size; normalise it",
            )
        if self.caps.fps and abs(video.fps - self.caps.fps) > 0.01:
            raise provider_exception(
                ErrorCode.INVALID, f"input video is {video.fps} fps, needs {self.caps.fps}"
            )
        limits = self.caps.duration_s
        if limits and not limits.min <= video.duration_s <= limits.max:
            raise provider_exception(
                ErrorCode.INVALID,
                f"input video lasts {video.duration_s:g}s, needs {limits.min}-{limits.max}s",
            )

    def _body(
        self,
        prompt: str,
        refs: ResolvedReferences,
        *,
        duration: int,
        ratio: str,
        lead_videos: tuple[str, ...] = (),
        previous_video: str | None = None,
    ) -> ProviderRequest:
        check_references(self.caps, refs)
        images = [{"image_url": r.url} for r in refs.of_media("image")]
        videos = [{"video_url": url} for url in lead_videos]
        videos += [{"video_url": r.url} for r in refs.of_media("video")]
        audios = [{"audio_url": r.url} for r in refs.of_media("audio")]
        if len(videos) > self.caps.max_ref_videos:
            raise provider_exception(
                ErrorCode.INVALID,
                f"{self.backend_id} accepts {self.caps.max_ref_videos} reference video(s)",
            )
        body: dict[str, Any] = {"model": self.caps.model, "prompt": prompt}
        if images:
            body["reference_images"] = images
        if videos:
            body["reference_videos"] = videos
        if audios:
            body["reference_audios"] = audios
        if previous_video is not None:
            body["previous_video"] = {"video_url": previous_video}
        body["duration"] = duration
        body["ratio"] = ratio
        if self.caps.resolution:
            body["resolution"] = self.caps.resolution
        if self.safety_identifier:
            body["safety_identifier"] = self.safety_identifier
        check_prompt_tags(body)
        return ProviderRequest.of(self.backend_id, body, self.caps.video_cost(duration))

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """generate, edit or continue (docs/plan.md, section 10)."""
        check_spec(self.caps, spec, refs)
        duration, ratio = video_params(self.caps, spec, refs)
        source = refs.source
        if spec.operator == "generate":
            return self._body(spec.prompt, refs, duration=duration, ratio=ratio)
        assert isinstance(source, ResolvedVideo)  # check_spec: edit and continue have one
        self.check_input_video(source)
        if spec.operator == "edit":
            text = " ".join(t for t in (spec.prompt.strip(), spec.instruction.strip()) if t)
            hint = region_hint(spec.region)
            prompt = f"Edit @Video1. {_shift_video_tags(text, 1)}" + (f" {hint}" if hint else "")
            return self._body(
                prompt, refs, duration=duration, ratio=ratio, lead_videos=(source.url,)
            )
        if spec.operator == "continue":
            return self._body(
                spec.prompt, refs, duration=duration, ratio=ratio, previous_video=source.url
            )
        raise provider_exception(
            ErrorCode.INVALID, f"{self.backend_id}: operator {spec.operator} not supported"
        )

    # ------------------------------------------------------------ network
    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self._client.request(
                method, self._url(path), headers=self._headers, **kwargs
            )
        except httpx.TimeoutException as exc:
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.backend_id}: {method} {path} timed out"
            ) from exc
        except httpx.TransportError as exc:
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.backend_id}: {method} {path} failed: {exc}"
            ) from exc
        if response.status_code >= 400:
            raise self._http_error(response, f"{method} {path}")
        return response

    def _http_error(self, response: httpx.Response, what: str) -> StudioError:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        code_name, message, retryable = _error_payload(payload)
        code = _CODES.get(code_name or "", code_from_http(response.status_code))
        if retryable is None:
            retryable = response.status_code >= 500
        detail = f"{self.backend_id}: {what} -> {response.status_code}"
        if message:
            detail += f": {message}"
        extra: dict[str, Any] = {"http_status": response.status_code}
        if retry_after := response.headers.get("retry-after"):
            extra["retry_after"] = retry_after
        return provider_exception(code, detail, retryable=retryable, **extra)

    async def submit(self, req: ProviderRequest) -> JobHandle:
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        check_prompt_tags(req.body)
        response = await self._send("POST", "/videos", json=req.body)
        data = response.json()
        job_id = data.get("id") if isinstance(data, Mapping) else None
        if not isinstance(job_id, str) or not job_id:
            raise ProviderError(f"{self.backend_id}: no job id in the create response")
        log.info(
            "provider.submitted",
            backend=self.backend_id,
            provider_job_id=job_id,
            request_hash=req.request_hash,
        )
        return JobHandle(
            backend_id=self.backend_id, provider_job_id=job_id, submitted_at=datetime.now(UTC)
        )

    async def poll(self, handle: JobHandle) -> JobStatus:
        response = await self._send("GET", f"/videos/{handle.provider_job_id}")
        data = response.json()
        if not isinstance(data, Mapping):
            raise ProviderError(f"{self.backend_id}: unreadable status response")
        raw_status = str(data.get("status", "")).lower()
        state = _STATES.get(raw_status)
        if state is None:
            log.warning("provider.unknown_status", backend=self.backend_id, status=raw_status)
            state = JobState.RUNNING
        if state is not JobState.FAILED:
            return JobStatus(state=state, raw=dict(data))
        code_name, message, retryable = _error_payload(data)
        code = _CODES.get(code_name or "", ErrorCode.UNKNOWN)
        if raw_status in ("cancelled", "expired"):
            code, retryable = ErrorCode.UNKNOWN, False
        return JobStatus(
            state=JobState.FAILED,
            error_code=code,
            error_message=message or f"job {raw_status}",
            retryable=bool(retryable) and code is not ErrorCode.CONTENT_POLICY,
            raw=dict(data),
        )

    async def download(self, handle: JobHandle, dest: Path) -> Path:
        """Stream the MP4 to `dest` (via a temporary file, so a cut download leaves nothing)."""
        path = f"/videos/{handle.provider_job_id}/content"
        tmp = dest.with_name(f".{dest.name}.part")
        await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
        try:
            async with self._client.stream(
                "GET", self._url(path), headers=self._headers, follow_redirects=True
            ) as response:
                if response.status_code >= 400:
                    await response.aread()
                    raise self._http_error(response, f"GET {path}")
                size = 0
                with tmp.open("wb") as out:
                    async for chunk in response.aiter_bytes():
                        out.write(chunk)
                        size += len(chunk)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            await asyncio.to_thread(tmp.unlink, missing_ok=True)
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.backend_id}: download failed: {exc}"
            ) from exc
        except BaseException:
            await asyncio.to_thread(tmp.unlink, missing_ok=True)
            raise
        if size == 0:
            await asyncio.to_thread(tmp.unlink, missing_ok=True)
            raise ProviderError(f"{self.backend_id}: empty download for {handle.provider_job_id}")
        await asyncio.to_thread(tmp.replace, dest)
        return dest
