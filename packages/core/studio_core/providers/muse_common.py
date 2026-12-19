"""What the Muse adapters share (Meta Model API and fal, video and image; docs/plan.md,
section 10): prompt tags, edits and variations worded in the prompt, input clip checks and the
HTTP plumbing (errors normalised, downloads streamed to a temporary file)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from studio_core.errors import ProviderError, StudioError
from studio_core.ir.lab import GenerationSpec
from studio_core.media.probe import MediaTools
from studio_core.providers.base import (
    OUTPUT_SIZES,
    TAG_PATTERN,
    ErrorCode,
    ModelCapabilities,
    ProviderRequest,
    ResolvedImage,
    ResolvedReferences,
    ResolvedVideo,
    check_spec,
    code_from_http,
    image_params,
    output_size,
    provider_exception,
    region_fallback,
    region_hint,
)

__all__ = [
    "ErrorInfo",
    "HttpBackend",
    "ImageCall",
    "check_input_video",
    "check_tag_counts",
    "edit_prompt",
    "image_call",
    "image_extension",
    "image_prompt",
    "normalize_input_video",
    "region_hint",
    "shift_tags",
    "shift_video_tags",
]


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


def shift_tags(text: str, kind: str, by: int) -> str:
    """Renumber the @{kind}N tags of `text` (a source put first takes @{kind}1)."""
    return TAG_PATTERN.sub(
        lambda m: f"@{kind}{int(m.group(2)) + by}" if m.group(1) == kind else m.group(0), text
    )


def shift_video_tags(text: str, by: int) -> str:
    return shift_tags(text, "Video", by)


def edit_prompt(spec: GenerationSpec) -> str:
    """The source clip is @Video1, so the spec's own video tags shift by one (a region is
    already in the instruction: see `region_fallback`)."""
    text = " ".join(t for t in (spec.prompt.strip(), spec.instruction.strip()) if t)
    return f"Edit @Video1. {shift_video_tags(text, 1)}"


def image_prompt(spec: GenerationSpec) -> str:
    """The text sent for an image spec. Edits and variations put the source first, so it is
    @Image1 and the spec's own image tags shift by one."""
    text = " ".join(t for t in (spec.prompt.strip(), spec.instruction.strip()) if t)
    if spec.operator == "generate":
        return text
    shifted = shift_tags(text, "Image", 1)
    if spec.operator == "edit":
        return f"Edit @Image1. {shifted}"
    lead = "Make a variation of @Image1: same subject, identity, palette and style."
    return f"{lead} {shifted}" if shifted else lead


@dataclass(frozen=True)
class ImageCall:
    """An image spec checked and resolved, ready to be put in a provider's wire format."""

    prompt: str
    images: list[str]  # input image URLs, the source first (@Image1)
    mask: str | None
    width: int
    height: int
    n: int
    cost_usd: float


def image_call(
    caps: ModelCapabilities, spec: GenerationSpec, refs: ResolvedReferences
) -> ImageCall:
    """generate, edit or variation of an image, checked against the capabilities: a region
    without mask support becomes words (`region_fallback`), sizes follow `image_sizes`, the
    source counts among the input images and every @ImageN has its image."""
    spec = region_fallback(caps, spec)
    check_spec(caps, spec, refs)
    width, height = image_params(caps, spec, refs)
    images: list[str] = []
    if spec.source_asset_id is not None:
        assert isinstance(refs.source, ResolvedImage)  # check_spec: an image source
        images.append(refs.source.url)
    images += [r.url for r in refs.of_media("image")]
    if len(images) > caps.max_ref_images:
        raise provider_exception(
            ErrorCode.INVALID,
            f"{caps.backend_id} accepts {caps.max_ref_images} input image(s), got {len(images)}",
        )
    masked = spec.region is not None and spec.region.mask_asset_id is not None
    prompt = image_prompt(spec)
    check_tag_counts(prompt, {"Image": len(images)})
    return ImageCall(
        prompt=prompt,
        images=images,
        mask=refs.mask.url if masked and refs.mask is not None else None,
        width=width,
        height=height,
        n=spec.n_outputs,
        cost_usd=caps.image_cost(spec.n_outputs),
    )


def image_extension(head: bytes) -> str:
    """File extension of image bytes (PNG, JPEG or WebP), from their signature."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    raise ProviderError("the provider returned something that is not a PNG, JPEG or WebP image")


def _head(path: Path, size: int = 12) -> bytes:
    with path.open("rb") as file:
        return file.read(size)


def output_stem(req: ProviderRequest, index: int) -> str:
    """Name of the `index`-th output of a request (as the fakes name theirs)."""
    return f"{req.request_hash[:16]}-{index + 1:02d}"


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

    async def save_image(self, data: bytes, dest_dir: Path, stem: str) -> Path:
        """Write returned image bytes as `stem` + their real extension."""
        if not data:
            raise ProviderError(f"{self.backend_id}: empty image")
        path = dest_dir / f"{stem}{image_extension(data[:12])}"
        await asyncio.to_thread(dest_dir.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)
        return path

    async def fetch_image(self, url: str, dest_dir: Path, stem: str) -> Path:
        """Stream an output URL (a CDN: no provider key sent) to `stem` + its extension."""
        raw = await self.stream_to(url, dest_dir / f"{stem}.download", {})
        try:
            ext = image_extension(await asyncio.to_thread(_head, raw))
        except ProviderError:
            await asyncio.to_thread(raw.unlink, missing_ok=True)
            raise
        path = raw.with_suffix(ext)
        await asyncio.to_thread(raw.replace, path)
        return path
