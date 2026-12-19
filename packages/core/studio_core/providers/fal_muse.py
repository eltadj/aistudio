"""Muse Video 2 and Muse Image 2 on fal: the fallback route to the same models (docs/plan.md,
section 10). Same inputs and checks as the Meta adapters; only the wire format differs.

Video, through the queue:

    POST {queue}/{model}/{endpoint}          input JSON -> {"request_id", "status_url", ...}
    GET  {queue}/{model}/requests/{id}/status  IN_QUEUE | IN_PROGRESS | COMPLETED
    GET  {queue}/{model}/requests/{id}         {"video": {"url": ...}} (fal CDN, no auth)

Images, synchronous: POST {run}/{model}[/edit] -> {"images": [{"url": ...}, ...]}; `/edit`
as soon as there is an input image (source first, @Image1), as with Meta.

Endpoints by operator: generate -> reference-to-video, edit -> video-to-video,
continue -> continue-video. `ProviderRequest.body` is {"endpoint", "input"}: the endpoint is
part of the exact request (and of its sha256); only `input` goes over the wire.

Edits: the source clip is `video_url` and counts as @Video1 (the spec's video tags shift by
one, as with Meta); continuations: `video_url` is the previous clip, not a tagged reference.
The field names follow fal's usual schema (image_urls, video_urls, audio_urls, aspect_ratio,
num_images, image_size, mask_url): the real-API smoke script (M3-08) checks them, see
docs/decisions.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from studio_core.errors import ConfigError, ProviderError
from studio_core.ir.lab import GenerationSpec
from studio_core.logging import get_logger
from studio_core.providers.base import (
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
    provider_exception,
    region_fallback,
    video_params,
)
from studio_core.providers.muse_common import (
    ErrorInfo,
    HttpBackend,
    check_input_video,
    check_tag_counts,
    edit_prompt,
    image_call,
    output_stem,
)

DEFAULT_QUEUE_URL = "https://queue.fal.run"
DEFAULT_RUN_URL = "https://fal.run"
VIDEO_ENDPOINTS = {
    "generate": "reference-to-video",
    "edit": "video-to-video",
    "continue": "continue-video",
}
_TAGGED_SOURCE = "/video-to-video"  # the endpoint whose `video_url` is @Video1

_STATES = {
    "IN_QUEUE": JobState.QUEUED,
    "IN_PROGRESS": JobState.RUNNING,
    "COMPLETED": JobState.COMPLETED,
}
_RETRYABLE = (ErrorCode.OVERLOADED, ErrorCode.RATE_LIMITED)

log = get_logger("providers.fal_muse")


def check_input_tags(body: Mapping[str, Any]) -> None:
    """Every tag of the input's prompt must have its media in the input (`video_url` counts
    as @Video1 on video-to-video only)."""
    payload = body.get("input") or {}
    source_tagged = str(body.get("endpoint", "")).endswith(_TAGGED_SOURCE)
    videos = len(payload.get("video_urls") or []) + int(
        source_tagged and bool(payload.get("video_url"))
    )
    check_tag_counts(
        str(payload.get("prompt", "")),
        {
            "Image": len(payload.get("image_urls") or []),
            "Video": videos,
            "Audio": len(payload.get("audio_urls") or []),
        },
    )


def _secret(caps: ModelCapabilities, api_key: str | SecretStr | None) -> str:
    secret = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
    if not secret:
        raise ConfigError(f"{caps.backend_id}: FAL_KEY is not set")
    if caps.model is None:
        raise ConfigError(f"{caps.backend_id}: capabilities name no model")
    return secret


class FalBackend(HttpBackend):
    """fal's key, queue protocol and error bodies, shared by the fal adapters."""

    codes = {
        "content_policy_violation": ErrorCode.CONTENT_POLICY,
        "rate_limited": ErrorCode.RATE_LIMITED,
        "internal_server_error": ErrorCode.OVERLOADED,
        "generation_timeout": ErrorCode.OVERLOADED,
        "downstream_service_error": ErrorCode.OVERLOADED,
        "downstream_service_unavailable": ErrorCode.OVERLOADED,
        "runner_unavailable": ErrorCode.OVERLOADED,
    }

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        api_key: str | SecretStr | None,
        queue_url: str = DEFAULT_QUEUE_URL,
        run_url: str = DEFAULT_RUN_URL,
        client: httpx.AsyncClient | None = None,
        http_timeout_s: float = 60.0,
    ) -> None:
        secret = _secret(caps, api_key)
        super().__init__(client, http_timeout_s)
        self.caps = caps
        self.backend_id = caps.backend_id
        self.model = str(caps.model).strip("/")
        self.queue_url = queue_url.rstrip("/")
        self.run_url = run_url.rstrip("/")
        self._headers = {"Authorization": f"Key {secret}"}

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    @staticmethod
    def error_info(payload: Any) -> ErrorInfo:
        """{"detail": "..."}, {"detail": [{"type", "msg", "loc"}, ...]} or, in a finished
        status, {"error": "...", "error_type": "..."}."""
        if not isinstance(payload, Mapping):
            return None, None, None
        if isinstance(payload.get("error"), str):
            error_type = payload.get("error_type")
            return (error_type if isinstance(error_type, str) else None), payload["error"], None
        detail = payload.get("detail")
        if isinstance(detail, str):
            return None, detail, None
        if isinstance(detail, list) and detail and all(isinstance(d, Mapping) for d in detail):
            kind = detail[0].get("type")
            message = "; ".join(str(d.get("msg", "")) for d in detail if d.get("msg"))
            return (kind if isinstance(kind, str) else None), message or None, None
        return None, None, None

    def _requests_url(self, request_id: str) -> str:
        return f"{self.queue_url}/{self.model}/requests/{request_id}"

    async def _enqueue(self, req: ProviderRequest) -> JobHandle:
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        endpoint = str(req.body.get("endpoint", ""))
        if not endpoint.startswith(f"{self.model}/"):
            raise provider_exception(
                ErrorCode.INVALID, f"endpoint {endpoint!r} is not one of {self.model}"
            )
        response = await self.send(
            "POST", f"{self.queue_url}/{endpoint}", self._headers, json=req.body.get("input")
        )
        data = response.json()
        request_id = data.get("request_id") if isinstance(data, Mapping) else None
        if not isinstance(request_id, str) or not request_id:
            raise ProviderError(f"{self.backend_id}: no request_id in the queue response")
        log.info(
            "provider.submitted",
            backend=self.backend_id,
            provider_job_id=request_id,
            request_hash=req.request_hash,
        )
        return JobHandle(
            backend_id=self.backend_id, provider_job_id=request_id, submitted_at=datetime.now(UTC)
        )

    async def poll(self, handle: JobHandle) -> JobStatus:
        response = await self.send(
            "GET", f"{self._requests_url(handle.provider_job_id)}/status", self._headers
        )
        data = response.json()
        if not isinstance(data, Mapping):
            raise ProviderError(f"{self.backend_id}: unreadable status response")
        raw_status = str(data.get("status", "")).upper()
        state = _STATES.get(raw_status)
        if state is None:
            log.warning("provider.unknown_status", backend=self.backend_id, status=raw_status)
            state = JobState.RUNNING
        if not (state is JobState.COMPLETED and data.get("error")):
            return JobStatus(state=state, raw=dict(data))
        code_name, message, _ = self.error_info(data)
        code = self.codes.get(code_name or "", ErrorCode.UNKNOWN)
        return JobStatus(
            state=JobState.FAILED,
            error_code=code,
            error_message=message or "job failed",
            retryable=code in _RETRYABLE,
            raw=dict(data),
        )

    async def _result(self, handle: JobHandle) -> Mapping[str, Any]:
        response = await self.send("GET", self._requests_url(handle.provider_job_id), self._headers)
        data = response.json()
        if not isinstance(data, Mapping):
            raise ProviderError(
                f"{self.backend_id}: unreadable result for {handle.provider_job_id}"
            )
        return data


class FalMuseVideoBackend(FalBackend):
    """Implements VideoBackend for `fal.muse-video-2`."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """generate, edit or continue, as with the Meta adapter (docs/plan.md, section 10)."""
        spec = region_fallback(self.caps, spec)  # a region becomes words (no mask)
        check_spec(self.caps, spec, refs)
        duration, ratio = video_params(self.caps, spec, refs)
        endpoint = VIDEO_ENDPOINTS.get(spec.operator)
        if endpoint is None:
            raise provider_exception(
                ErrorCode.INVALID, f"{self.backend_id}: operator {spec.operator} not supported"
            )
        prompt, source = spec.prompt, None
        if spec.operator != "generate":
            assert isinstance(refs.source, ResolvedVideo)  # check_spec: edit and continue
            check_input_video(self.caps, refs.source)
            source = refs.source.url
            if spec.operator == "edit":
                prompt = edit_prompt(spec)
        return self._request(
            f"{self.model}/{endpoint}",
            prompt,
            refs,
            duration=duration,
            ratio=ratio,
            source=source,
            source_tagged=spec.operator == "edit",
        )

    def _request(
        self,
        endpoint: str,
        prompt: str,
        refs: ResolvedReferences,
        *,
        duration: int,
        ratio: str,
        source: str | None,
        source_tagged: bool,
    ) -> ProviderRequest:
        check_references(self.caps, refs)
        images = [r.url for r in refs.of_media("image")]
        videos = [r.url for r in refs.of_media("video")]
        audios = [r.url for r in refs.of_media("audio")]
        if len(videos) + int(source_tagged) > self.caps.max_ref_videos:
            raise provider_exception(
                ErrorCode.INVALID,
                f"{self.backend_id} accepts {self.caps.max_ref_videos} reference video(s)",
            )
        payload: dict[str, Any] = {"prompt": prompt}
        if source is not None:
            payload["video_url"] = source
        if images:
            payload["image_urls"] = images
        if videos:
            payload["video_urls"] = videos
        if audios:
            payload["audio_urls"] = audios
        payload["duration"] = duration
        payload["aspect_ratio"] = ratio
        if self.caps.resolution:
            payload["resolution"] = self.caps.resolution
        body = {"endpoint": endpoint, "input": payload}
        check_input_tags(body)
        return ProviderRequest.of(self.backend_id, body, self.caps.video_cost(duration))

    async def submit(self, req: ProviderRequest) -> JobHandle:
        check_input_tags(req.body)
        return await self._enqueue(req)

    async def download(self, handle: JobHandle, dest: Path) -> Path:
        """Fetch the result, then stream the MP4 from fal's CDN (no auth header there)."""
        result = await self._result(handle)
        video = result.get("video")
        url = video.get("url") if isinstance(video, Mapping) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ProviderError(f"{self.backend_id}: no video URL in {handle.provider_job_id}")
        return await self.stream_to(url, dest, {})


class FalMuseImageBackend(FalBackend):
    """Implements ImageBackend for `fal.muse-image-2` (synchronous endpoint)."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """generate, edit or variation, as with the Meta adapter (docs/plan.md, section 10)."""
        call = image_call(self.caps, spec, refs)
        payload: dict[str, Any] = {"prompt": call.prompt}
        if call.images:
            payload["image_urls"] = call.images
        if call.mask is not None:
            payload["mask_url"] = call.mask
        payload["num_images"] = call.n
        payload["image_size"] = {"width": call.width, "height": call.height}
        payload["output_format"] = "png"
        endpoint = f"{self.model}/edit" if call.images else self.model
        body = {"endpoint": endpoint, "input": payload}
        check_input_tags(body)
        return ProviderRequest.of(self.backend_id, body, call.cost_usd)

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]:
        """Run the model and copy each returned image from fal's CDN (no auth header there)."""
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        endpoint = str(req.body.get("endpoint", ""))
        if endpoint not in (self.model, f"{self.model}/edit"):
            raise provider_exception(
                ErrorCode.INVALID, f"endpoint {endpoint!r} is not one of {self.model}"
            )
        check_input_tags(req.body)
        response = await self.send(
            "POST",
            f"{self.run_url}/{endpoint}",
            self._headers,
            json=req.body["input"],
            timeout=self.caps.timeout_s,
        )
        data = response.json()
        images = data.get("images") if isinstance(data, Mapping) else None
        if not isinstance(images, list) or not images:
            raise ProviderError(f"{self.backend_id}: no image in the response")
        paths = []
        for index, image in enumerate(images):
            url = image.get("url") if isinstance(image, Mapping) else None
            if not isinstance(url, str) or not url.startswith("https://"):
                raise ProviderError(f"{self.backend_id}: output {index + 1} has no image URL")
            paths.append(await self.fetch_image(url, dest_dir, output_stem(req, index)))
        expected = req.body["input"].get("num_images")
        if expected != len(paths):
            log.warning(
                "provider.output_count",
                backend=self.backend_id,
                expected=expected,
                received=len(paths),
                request_hash=req.request_hash,
            )
        return paths
