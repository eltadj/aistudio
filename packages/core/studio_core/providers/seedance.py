"""Seedance 2.5 on fal: the second video engine (docs/plan.md, section 10; ADR 0017).

The same queue, key and error bodies as the other fal adapters; another input:

- `text-to-video`: no reference;
- `image-to-video`: one image of role `keyframe` and nothing else, the first frame
  (`image_url`); two of them, the first and the last (`end_image_url`);
- `reference-to-video`: everything else. `image_urls`, `video_urls` and `audio_urls` are
  @Image1…, @Video1…, @Audio1… in the order sent, and `task` says what the videos are for:
  `reference` (a movement to follow), `editing` or `extension` (the clip to change or to carry
  on is @Video1; the model keeps its frame, and its length for an edit).

fal bills tokens: so much per second made, and once a video is sent another rate for the
seconds sent and made alike (`with_video_usd` in config/pricing.yaml).
"""

from __future__ import annotations

import re
from typing import Any

from studio_core.ir.generation import RefRole
from studio_core.ir.lab import GenerationSpec
from studio_core.providers.base import (
    ErrorCode,
    ProviderRequest,
    ResolvedReference,
    ResolvedReferences,
    ResolvedVideo,
    billed_seconds,
    check_references,
    check_spec,
    provider_exception,
    region_fallback,
    video_params,
)
from studio_core.providers.fal_muse import (
    IMAGE_TO_VIDEO,
    REFERENCE_TO_VIDEO,
    TEXT_TO_VIDEO,
    FalVideoBackend,
    check_input_tags,
)
from studio_core.providers.muse_common import check_input_video, edit_prompt, shift_video_tags

AUTO = "auto"
_FRAMES = {"1": "the first image", "2": "the last image"}
_FRAME_TAG = re.compile(r"@Image([12])\b")


class SeedanceBackend(FalVideoBackend):
    """Implements VideoBackend for `fal.seedance-2.5`."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        spec = region_fallback(self.caps, spec)  # a region becomes words (no mask)
        check_spec(self.caps, spec, refs)
        duration, ratio = video_params(self.caps, spec, refs)
        check_references(self.caps, refs)
        images, videos, audios = (
            [r.url for r in refs.of_media(m)] for m in ("image", "video", "audio")
        )
        payload: dict[str, Any] = {"prompt": spec.prompt}
        endpoint = REFERENCE_TO_VIDEO
        if spec.operator in ("edit", "continue"):
            assert isinstance(refs.source, ResolvedVideo)  # check_spec: both have a source
            check_input_video(self.caps, refs.source)
            self._check_edit_videos(videos)
            videos = [refs.source.url, *videos]
            ratio = AUTO  # the frame of the clip received
        if spec.operator == "edit":
            payload["prompt"] = edit_prompt(spec)
            payload["task"] = "editing"
        elif spec.operator == "continue":
            payload["prompt"] = (
                f"Carry on from the end of @Video1. {shift_video_tags(spec.prompt, 1)}"
            )
            payload["task"] = "extension"
        elif not refs.items:
            endpoint = TEXT_TO_VIDEO
        elif _only_frames(refs.items):
            endpoint = IMAGE_TO_VIDEO
            payload["prompt"] = _FRAME_TAG.sub(lambda m: _FRAMES[m.group(1)], spec.prompt)
            payload["image_url"] = images[0]
            if len(images) == 2:
                payload["end_image_url"] = images[1]
            images = []
            ratio = AUTO
        else:
            payload["task"] = "reference"
        self._check_lengths(refs)
        if images:
            payload["image_urls"] = images
        if videos:
            payload["video_urls"] = videos
        if audios:
            payload["audio_urls"] = audios
        payload["duration"] = AUTO if spec.operator == "edit" else str(duration)
        payload["aspect_ratio"] = ratio
        payload["resolution"] = self.caps.resolution
        payload["generate_audio"] = True
        payload["codec"] = "H264"  # what every browser plays, and our FFmpeg passes read
        body = {"endpoint": f"{self.model}/{endpoint}", "input": payload}
        check_input_tags(body)
        self.check_schema(body)
        seconds, with_video = billed_seconds(self.caps, spec, refs)
        usd = self.estimate_units(seconds, with_video=with_video)
        return ProviderRequest.of(self.backend_id, body, usd)

    def _check_lengths(self, refs: ResolvedReferences) -> None:
        """The videos of a request, the clip itself included, and its sounds last 30 s at most
        in all (`max_ref_seconds`)."""
        limit = self.caps.max_ref_seconds
        if limit is None:
            return
        source = refs.source.duration_s if isinstance(refs.source, ResolvedVideo) else 0.0
        for media, own in (("video", source), ("audio", 0.0)):
            total = own + sum(r.duration_s or 0 for r in refs.items if r.item.media == media)
            if total > limit:
                raise provider_exception(
                    ErrorCode.INVALID,
                    f"{self.backend_id}: {total:g}s of reference {media}, {limit:g}s at most",
                )


def _only_frames(items: list[ResolvedReference]) -> bool:
    """One or two images to start from (and end on), and nothing else."""
    return len(items) <= len(_FRAMES) and all(r.item.role is RefRole.KEYFRAME for r in items)
