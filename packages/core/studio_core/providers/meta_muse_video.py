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

import hashlib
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
    video_params,
)
from studio_core.providers.muse_common import (
    ErrorInfo,
    HttpBackend,
    check_input_video,
    check_tag_counts,
    edit_prompt,
    normalize_input_video,
    region_hint,
)

__all__ = [
    "MetaMuseVideoBackend",
    "check_prompt_tags",
    "normalize_input_video",
    "region_hint",
    "safety_identifier_for",
]

DEFAULT_BASE_URL = "https://api.meta.ai/v1"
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

log = get_logger("providers.meta_muse_video")


def safety_identifier_for(user: str) -> str:
    """Stable, non-reversible id sent as `safety_identifier`: never the e-mail itself."""
    return hashlib.sha256(f"studio:{user.strip().lower()}".encode()).hexdigest()[:32]


def check_prompt_tags(body: Mapping[str, Any]) -> None:
    """Every tag of the body's prompt must have its media in the body's arrays."""
    check_tag_counts(
        str(body.get("prompt", "")),
        {kind: len(body.get(array) or []) for kind, array in _ARRAYS.items()},
    )


class MetaMuseVideoBackend(HttpBackend):
    """Implements VideoBackend for `meta.muse-video-2`."""

    codes = {
        "content_policy_violation": ErrorCode.CONTENT_POLICY,
        "service_overloaded": ErrorCode.OVERLOADED,
        "rate_limit_exceeded": ErrorCode.RATE_LIMITED,
        "invalid_request_error": ErrorCode.INVALID,
        "invalid_request": ErrorCode.INVALID,
    }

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
        super().__init__(client, http_timeout_s)
        self.caps = caps
        self.backend_id = caps.backend_id
        self.base_url = base_url.rstrip("/")
        self.safety_identifier = safety_identifier
        self._headers = {"Authorization": f"Bearer {secret}"}

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    @staticmethod
    def error_info(payload: Any) -> ErrorInfo:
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

    # ------------------------------------------------------------ pure builder
    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """generate, edit or continue (docs/plan.md, section 10)."""
        check_spec(self.caps, spec, refs)
        duration, ratio = video_params(self.caps, spec, refs)
        if spec.operator == "generate":
            return self._body(spec.prompt, refs, duration=duration, ratio=ratio)
        source = refs.source
        assert isinstance(source, ResolvedVideo)  # check_spec: edit and continue have one
        check_input_video(self.caps, source)
        if spec.operator == "edit":
            return self._body(
                edit_prompt(spec), refs, duration=duration, ratio=ratio, lead_video=source.url
            )
        if spec.operator == "continue":
            return self._body(
                spec.prompt, refs, duration=duration, ratio=ratio, previous_video=source.url
            )
        raise provider_exception(
            ErrorCode.INVALID, f"{self.backend_id}: operator {spec.operator} not supported"
        )

    def _body(
        self,
        prompt: str,
        refs: ResolvedReferences,
        *,
        duration: int,
        ratio: str,
        lead_video: str | None = None,
        previous_video: str | None = None,
    ) -> ProviderRequest:
        check_references(self.caps, refs)
        images = [{"image_url": r.url} for r in refs.of_media("image")]
        videos = [{"video_url": lead_video}] if lead_video else []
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

    # ------------------------------------------------------------ network
    async def submit(self, req: ProviderRequest) -> JobHandle:
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        check_prompt_tags(req.body)
        response = await self.send("POST", f"{self.base_url}/videos", self._headers, json=req.body)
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
        response = await self.send(
            "GET", f"{self.base_url}/videos/{handle.provider_job_id}", self._headers
        )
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
        code_name, message, retryable = self.error_info(data)
        code = self.codes.get(code_name or "", ErrorCode.UNKNOWN)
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
        """Stream the MP4 to `dest` (copy it at once: Meta deletes it after 30 days)."""
        return await self.stream_to(
            f"{self.base_url}/videos/{handle.provider_job_id}/content", dest, self._headers
        )
