"""Muse Video 2 and Muse Image 2 on fal: the fallback route to the same models (docs/plan.md,
section 10). Same inputs and checks as the Meta adapters; only the wire format differs.

Video, through the queue:

    POST {queue}/{model}/{endpoint}          input JSON -> {"request_id", "status_url", ...}
    GET  {queue}/{model}/requests/{id}/status  IN_QUEUE | IN_PROGRESS | COMPLETED
    GET  {queue}/{model}/requests/{id}         {"video": {"url": ...}} (fal CDN, no auth)

Images, synchronous: POST {run}/{model}[/edit] -> {"images": [{"url": ...}, ...]}; `/edit`
as soon as there is an input image (source first, @Image1), as with Meta.

Each video endpoint has its own schema (versioned in `schemas/fal`, ST-10), so a generation
is routed by what it carries:

- `text-to-video`: no reference;
- `image-to-video`: a single image of role `keyframe` and nothing else (« Animer cette
  image »), sent as `image_url`, the first frame;
- `reference-to-video`: images and voices as `reference_image_urls` and
  `reference_audio_urls` (@Image1…, @Audio1… in the order sent). Video references are not
  accepted there.
- an edit goes to `video-to-video`: `video_urls`, the source clip first (@Video1), then the
  reference videos;
- a continuation goes to `continue-video`: `video_url` is the clip to extend, untagged.

`ProviderRequest.body` is {"endpoint", "input"}: the endpoint is part of the exact request
(and of its sha256); only `input` goes over the wire.
"""

from __future__ import annotations

import re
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
    ProviderBilling,
    ProviderRequest,
    ResolvedReferences,
    ResolvedVideo,
    billed_seconds,
    check_references,
    check_spec,
    only_frames,
    provider_exception,
    region_fallback,
    video_params,
)
from studio_core.providers.fal_schema import input_problems
from studio_core.providers.muse_common import (
    ErrorInfo,
    HttpBackend,
    check_input_video,
    check_tag_counts,
    edit_prompt,
    image_call,
    output_stem,
)
from studio_core.providers.pricing import PriceBook

DEFAULT_QUEUE_URL = "https://queue.fal.run"
DEFAULT_RUN_URL = "https://fal.run"
TEXT_TO_VIDEO = "text-to-video"
IMAGE_TO_VIDEO = "image-to-video"
REFERENCE_TO_VIDEO = "reference-to-video"
VIDEO_TO_VIDEO = "video-to-video"
CONTINUE_VIDEO = "continue-video"
FIRST_FRAME_TAG = re.compile(r"@Image1\b")

_STATES = {
    "IN_QUEUE": JobState.QUEUED,
    "IN_PROGRESS": JobState.RUNNING,
    "COMPLETED": JobState.COMPLETED,
}
_RETRYABLE = (ErrorCode.OVERLOADED, ErrorCode.RATE_LIMITED)

log = get_logger("providers.fal_muse")


def check_input_tags(body: Mapping[str, Any]) -> None:
    """Every tag of the input's prompt must have its media in the input. On video-to-video
    the source clip is `video_urls[0]`, @Video1; image-to-video takes no tag."""
    payload = body.get("input") or {}
    check_tag_counts(
        str(payload.get("prompt", "")),
        {
            "Image": len(payload.get("reference_image_urls") or payload.get("image_urls") or []),
            "Video": len(payload.get("reference_video_urls") or payload.get("video_urls") or []),
            "Audio": len(payload.get("reference_audio_urls") or payload.get("audio_urls") or []),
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
        prices: PriceBook | None = None,
    ) -> None:
        secret = _secret(caps, api_key)
        super().__init__(client, http_timeout_s, prices)
        self.caps = caps
        self.backend_id = caps.backend_id
        self.model = str(caps.model).strip("/")
        self.queue_url = queue_url.rstrip("/")
        self.run_url = run_url.rstrip("/")
        self._headers = {"Authorization": f"Key {secret}"}
        self._billing: dict[str, ProviderBilling] = {}

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    def pop_billing(self, request_hash: str) -> ProviderBilling | None:
        """What fal said about a synchronous call run here: its request id (header
        `x-fal-request-id`, matched later against the billing events) and, when the
        endpoint reports one, the cost of the call (ST-12)."""
        return self._billing.pop(request_hash, None)

    def _keep_billing(
        self, req: ProviderRequest, response: httpx.Response, data: Mapping[str, Any]
    ) -> None:
        usage = data.get("usage")
        usage = dict(usage) if isinstance(usage, Mapping) else {}
        cost = usage.get("cost")
        self._billing[req.request_hash] = ProviderBilling(
            request_id=response.headers.get("x-fal-request-id"),
            usd=float(cost) if isinstance(cost, int | float) and cost >= 0 else None,
            usage=usage,
        )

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

    def check_schema(self, body: Mapping[str, Any]) -> None:
        """Refuse what the endpoint's published schema would ignore or reject (ST-10)."""
        problems = input_problems(str(body["endpoint"]), body["input"])
        if problems:
            raise provider_exception(
                ErrorCode.INVALID,
                f"{self.backend_id}: {body['endpoint']} would refuse the request: "
                + "; ".join(problems),
            )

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
            error_message=": ".join(p for p in (code_name, message) if p) or "job failed",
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


class FalVideoBackend(FalBackend):
    """A video model of fal: a queued job, then an MP4 on fal's CDN."""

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

    def _check_edit_videos(self, videos: list[str]) -> None:
        """The clip to edit takes one of the model's places for videos."""
        if len(videos) + 1 > self.caps.max_ref_videos:
            raise provider_exception(
                ErrorCode.INVALID,
                f"{self.backend_id} accepts {self.caps.max_ref_videos} reference video(s) "
                "with the clip to edit",
            )


class FalMuseVideoBackend(FalVideoBackend):
    """Implements VideoBackend for `fal.muse-video-2`."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """generate, edit or continue, routed to the endpoint whose schema fits (ST-10)."""
        spec = region_fallback(self.caps, spec)  # a region becomes words (no mask)
        check_spec(self.caps, spec, refs)
        duration, ratio = video_params(self.caps, spec, refs)
        check_references(self.caps, refs)
        images = [r.url for r in refs.of_media("image")]
        videos = [r.url for r in refs.of_media("video")]
        audios = [r.url for r in refs.of_media("audio")]
        payload: dict[str, Any] = {"prompt": spec.prompt}
        if spec.operator == "edit":
            assert isinstance(refs.source, ResolvedVideo)  # check_spec: edit has a source
            check_input_video(self.caps, refs.source)
            self._check_edit_videos(videos)
            endpoint = VIDEO_TO_VIDEO
            payload["prompt"] = edit_prompt(spec)
            payload["video_urls"] = [refs.source.url, *videos]
        elif spec.operator == "continue":
            assert isinstance(refs.source, ResolvedVideo)
            check_input_video(self.caps, refs.source)
            self._no_video_references(videos, "a continuation")
            endpoint = CONTINUE_VIDEO
            payload["video_url"] = refs.source.url
        elif spec.operator == "generate":
            self._no_video_references(videos, "a new video")
            if not images and not audios:
                endpoint = TEXT_TO_VIDEO
            elif only_frames(self.caps, [r.item for r in refs.items]):
                endpoint = IMAGE_TO_VIDEO
                payload["prompt"] = FIRST_FRAME_TAG.sub("the image", spec.prompt)
                payload["image_url"] = images[0]
                images = []
            else:
                endpoint = REFERENCE_TO_VIDEO
        else:
            raise provider_exception(
                ErrorCode.INVALID, f"{self.backend_id}: operator {spec.operator} not supported"
            )
        if images:
            payload["reference_image_urls"] = images
        if audios:
            payload["reference_audio_urls"] = audios
        payload["duration"] = duration
        payload["aspect_ratio"] = ratio
        if self.caps.resolution:
            payload["resolution"] = self.caps.resolution
        body = {"endpoint": f"{self.model}/{endpoint}", "input": payload}
        check_input_tags(body)
        self.check_schema(body)
        seconds, with_video = billed_seconds(self.caps, spec, refs)  # a clip sent is billed too
        usd = self.estimate_units(seconds, with_video=with_video)
        return ProviderRequest.of(self.backend_id, body, usd)

    def _no_video_references(self, videos: list[str], what: str) -> None:
        if videos:
            raise provider_exception(
                ErrorCode.INVALID,
                f"{self.backend_id} takes no reference video for {what}: "
                "edit the clip instead, or reference a frame of it as an image",
            )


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
        self.check_schema(body)
        return ProviderRequest.of(self.backend_id, body, self.estimate_units(call.n))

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
        if isinstance(data, Mapping):
            self._keep_billing(req, response, data)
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
