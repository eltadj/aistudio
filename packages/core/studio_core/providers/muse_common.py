"""What the Muse adapters share (Meta Model API and fal, video and image; docs/plan.md,
section 10): prompt tags, edits and variations worded in the prompt, image calls and input clip
checks. The HTTP plumbing is in `providers/http.py` (re-exported here)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from studio_core.ir.lab import GenerationSpec
from studio_core.media.probe import MediaTools
from studio_core.providers.base import (
    OUTPUT_SIZES,
    TAG_PATTERN,
    ErrorCode,
    ModelCapabilities,
    ResolvedImage,
    ResolvedReferences,
    ResolvedVideo,
    check_spec,
    image_params,
    output_size,
    provider_exception,
    region_fallback,
    region_hint,
)
from studio_core.providers.http import (
    ErrorInfo,
    HttpBackend,
    image_extension,
    output_stem,
)

__all__ = [
    "ErrorInfo",
    "HttpBackend",
    "ImageCall",
    "ImageInputs",
    "check_input_video",
    "check_tag_counts",
    "edit_prompt",
    "image_call",
    "image_extension",
    "image_inputs",
    "image_prompt",
    "normalize_input_video",
    "output_stem",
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
class ImageInputs:
    """An image spec checked, with what every image model receives: the prompt (@ImageN
    tags), the input image URLs (the source first, @Image1) and the mask, if any."""

    spec: GenerationSpec  # after `region_fallback`
    prompt: str
    images: list[str]
    mask: str | None


def image_inputs(
    caps: ModelCapabilities, spec: GenerationSpec, refs: ResolvedReferences
) -> ImageInputs:
    """generate, edit or variation of an image, checked against the capabilities: a region
    without mask support becomes words (`region_fallback`), the source counts among the input
    images and every @ImageN has its image."""
    spec = region_fallback(caps, spec)
    check_spec(caps, spec, refs)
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
    return ImageInputs(
        spec=spec,
        prompt=prompt,
        images=images,
        mask=refs.mask.url if masked and refs.mask is not None else None,
    )


@dataclass(frozen=True)
class ImageCall:
    """An image spec checked and resolved, ready to be put in a provider's wire format."""

    prompt: str
    images: list[str]  # input image URLs, the source first (@Image1)
    mask: str | None
    width: int
    height: int
    n: int


def image_call(
    caps: ModelCapabilities, spec: GenerationSpec, refs: ResolvedReferences
) -> ImageCall:
    """`image_inputs` for a model sized in pixels: sizes follow `image_sizes`."""
    inputs = image_inputs(caps, spec, refs)
    width, height = image_params(caps, inputs.spec, refs)
    return ImageCall(
        prompt=inputs.prompt,
        images=inputs.images,
        mask=inputs.mask,
        width=width,
        height=height,
        n=inputs.spec.n_outputs,
    )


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
