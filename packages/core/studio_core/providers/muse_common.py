"""What the Muse Video adapters share (Meta Model API and fal queue, docs/plan.md, section 10):
prompt tags, edits worded in the prompt, input clip checks and the HTTP plumbing (errors
normalised, downloads streamed to a temporary file)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from studio_core.errors import ProviderError, StudioError
from studio_core.ir.lab import GenerationSpec, Region
from studio_core.media.probe import MediaTools
from studio_core.providers.base import (
    OUTPUT_SIZES,
    TAG_PATTERN,
    ErrorCode,
    ModelCapabilities,
    ResolvedVideo,
    code_from_http,
    output_size,
    provider_exception,
)


# ---------------------------------------------------------------- prompts
def check_tag_counts(prompt: str, counts: Mapping[str, int]) -> None:
    """Every @ImageN / @VideoN / @AudioN must have its N-th media in what is sent
    (`counts`: {"Image": 2, "Video": 1, "Audio": 0})."""
    for kind, number in TAG_PATTERN.findall(prompt):
        available = counts.get(kind, 0)
        if not 1 <= int(number) <= available:
            raise provider_exception(
                ErrorCode.INVALID,
                f"prompt tag @{kind}{number} has no media ({available} {kind.lower()}(s) sent)",
            )


def shift_video_tags(text: str, by: int) -> str:
    return TAG_PATTERN.sub(
        lambda m: f"@Video{int(m.group(2)) + by}" if m.group(1) == "Video" else m.group(0), text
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


def edit_prompt(spec: GenerationSpec) -> str:
    """The source clip is @Video1, so the spec's own video tags shift by one."""
    text = " ".join(t for t in (spec.prompt.strip(), spec.instruction.strip()) if t)
    hint = region_hint(spec.region)
    return f"Edit @Video1. {shift_video_tags(text, 1)}" + (f" {hint}" if hint else "")


# ---------------------------------------------------------------- input clips
def check_input_video(caps: ModelCapabilities, video: ResolvedVideo) -> None:
    """Refuse a source clip the API would reject (normalise it first)."""
    sizes = OUTPUT_SIZES[caps.resolution or "720p"]
    allowed = {sizes[r] for r in caps.ratios if r in sizes}
    if (video.width, video.height) not in allowed:
        raise provider_exception(
            ErrorCode.INVALID,
            f"input video is {video.width}x{video.height}, not an output size; normalise it",
        )
    if caps.fps and abs(video.fps - caps.fps) > 0.01:
        raise provider_exception(
            ErrorCode.INVALID, f"input video is {video.fps} fps, needs {caps.fps}"
        )
    limits = caps.duration_s
    if limits and not limits.min <= video.duration_s <= limits.max:
        raise provider_exception(
            ErrorCode.INVALID,
            f"input video lasts {video.duration_s:g}s, needs {limits.min}-{limits.max}s",
        )


async def normalize_input_video(
    media: MediaTools, src: Path, dst: Path, *, ratio: str, fps: int = 24
) -> Path:
    """Re-encode a clip so Muse Video accepts it as an input (exact frame, 24 fps, no
    rotation): scale to fit, pad, force the frame rate, clear the rotation flag."""
    width, height = output_size(ratio)
    return await media.normalize_video(src, dst, width=width, height=height, fps=fps)


# ---------------------------------------------------------------- HTTP
ErrorInfo = tuple[str | None, str | None, bool | None]  # provider code, message, retryable


class HttpBackend:
    """HTTP plumbing of a job-based adapter. Subclasses name their error codes (`codes`)
    and say how to read an error body (`error_info`)."""

    backend_id: str
    codes: Mapping[str, ErrorCode] = {}

    def __init__(self, client: httpx.AsyncClient | None, timeout_s: float) -> None:
        self._client = client or httpx.AsyncClient(timeout=timeout_s)

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def error_info(payload: Any) -> ErrorInfo:
        raise NotImplementedError

    def http_error(self, response: httpx.Response, what: str) -> StudioError:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        code_name, message, retryable = self.error_info(payload)
        code = self.codes.get(code_name or "", code_from_http(response.status_code))
        if retryable is None:
            retryable = response.status_code >= 500
        detail = f"{self.backend_id}: {what} -> {response.status_code}"
        if message:
            detail += f": {message}"
        extra: dict[str, Any] = {"http_status": response.status_code}
        if retry_after := response.headers.get("retry-after"):
            extra["retry_after"] = retry_after
        return provider_exception(code, detail, retryable=retryable, **extra)

    async def send(
        self, method: str, url: str, headers: Mapping[str, str], **kwargs: Any
    ) -> httpx.Response:
        what = f"{method} {httpx.URL(url).path}"
        try:
            response = await self._client.request(method, url, headers=dict(headers), **kwargs)
        except httpx.TimeoutException as exc:
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.backend_id}: {what} timed out"
            ) from exc
        except httpx.TransportError as exc:
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.backend_id}: {what} failed: {exc}"
            ) from exc
        if response.status_code >= 400:
            raise self.http_error(response, what)
        return response

    async def stream_to(self, url: str, dest: Path, headers: Mapping[str, str]) -> Path:
        """Stream `url` to `dest` through a temporary file, so a cut download leaves
        nothing behind."""
        what = f"GET {httpx.URL(url).path}"
        tmp = dest.with_name(f".{dest.name}.part")
        await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
        try:
            async with self._client.stream(
                "GET", url, headers=dict(headers), follow_redirects=True
            ) as response:
                if response.status_code >= 400:
                    await response.aread()
                    raise self.http_error(response, what)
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
            raise ProviderError(f"{self.backend_id}: empty download from {what}")
        await asyncio.to_thread(tmp.replace, dest)
        return dest
