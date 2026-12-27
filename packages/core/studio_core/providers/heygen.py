"""HeyGen Video 1 on fal: the third video engine (ADR 0024).

The same queue, key and error bodies as the other fal adapters. It makes new videos only: no
route changes a clip or carries one on.

- `text-to-video`: no reference;
- `image-to-video`: one image of role `keyframe` and nothing else, the first frame
  (`image_url`); the clip takes the frame of that image;
- `reference-to-video`: everything else, so also a first image with the voice of whoever speaks.

References go in `reference_image_urls`, `reference_video_urls` and `reference_audio_urls`. The
prompt names them « Image 1 », « Video 1 », « Audio 1 » in the order sent, as the model it is
built on documents, where the studio writes @Image1.

fal bills the seconds made, at a price that follows the resolution and the route; from references,
the seconds of the videos sent too, and each image beyond the second (`Rate.video` of
config/pricing.yaml).
"""

from __future__ import annotations

from typing import Any

from studio_core.errors import ConfigError
from studio_core.ir.lab import GenerationSpec
from studio_core.providers.base import (
    TAG_PATTERN,
    ErrorCode,
    ProviderRequest,
    ResolvedReferences,
    billed_seconds,
    check_references,
    check_spec,
    only_frames,
    provider_exception,
    video_params,
)
from studio_core.providers.fal_muse import (
    FIRST_FRAME_TAG,
    IMAGE_TO_VIDEO,
    REFERENCE_TO_VIDEO,
    TEXT_TO_VIDEO,
    FalVideoBackend,
    check_input_tags,
)


def _named(prompt: str) -> str:
    """@Image1 as this model reads it: « Image 1 »."""
    return TAG_PATTERN.sub(lambda m: f"{m.group(1)} {m.group(2)}", prompt)


class HeyGenVideoBackend(FalVideoBackend):
    """Implements VideoBackend for `fal.heygen-video-1`."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        check_spec(self.caps, spec, refs)
        duration, ratio = video_params(self.caps, spec, refs)
        check_references(self.caps, refs)
        self._check_videos(refs)
        images, videos, audios = (
            [r.url for r in refs.of_media(m)] for m in ("image", "video", "audio")
        )
        payload: dict[str, Any] = {"prompt": _named(spec.prompt)}
        endpoint = REFERENCE_TO_VIDEO
        if not refs.items:
            endpoint = TEXT_TO_VIDEO
        elif only_frames(self.caps, [r.item for r in refs.items]):
            endpoint = IMAGE_TO_VIDEO
            payload["prompt"] = FIRST_FRAME_TAG.sub("the image", spec.prompt)
            payload["image_url"] = images[0]
        else:
            for field, urls in (("image", images), ("video", videos), ("audio", audios)):
                if urls:
                    payload[f"reference_{field}_urls"] = urls
        payload["duration"] = duration
        if endpoint != IMAGE_TO_VIDEO:  # which has the frame of its image
            payload["aspect_ratio"] = ratio
        resolution = str(self._setting(spec, "resolution") or self.caps.resolution)
        payload["resolution"] = resolution
        if (rewriting := self._setting(spec, "enhancement")) is not None:
            payload["prompt_enhancement"] = rewriting
        if (seed := spec.params.get("seed")) is not None:
            payload["seed"] = seed
        body = {"endpoint": f"{self.model}/{endpoint}", "input": payload}
        check_input_tags(body)
        self.check_schema(body)
        referenced = endpoint == REFERENCE_TO_VIDEO
        usd = self._estimate(spec, refs, resolution, referenced, len(images))
        return ProviderRequest.of(self.backend_id, body, usd)

    def _setting(self, spec: GenerationSpec, name: str) -> Any:
        """What was asked, else what the catalogue says."""
        declared = self.caps.params.get(name)
        return spec.params.get(name, None if declared is None else declared.default)

    def _estimate(
        self,
        spec: GenerationSpec,
        refs: ResolvedReferences,
        resolution: str,
        referenced: bool,
        images: int,
    ) -> float:
        if self.prices is None:
            raise ConfigError(f"{self.backend_id}: its price needs the price book")
        seconds, _ = billed_seconds(self.caps, spec, refs)
        quote = self.prices.quote_video(
            self.backend_id, seconds, resolution=resolution, referenced=referenced, images=images
        )
        return float(quote.usd)

    def _check_videos(self, refs: ResolvedReferences) -> None:
        """The reference videos last `max_ref_seconds` at most in all."""
        limit = self.caps.max_ref_seconds
        total = sum(r.duration_s or 0 for r in refs.of_media("video"))
        if limit is not None and total > limit:
            raise provider_exception(
                ErrorCode.INVALID,
                f"{self.backend_id}: {total:g}s of reference video, {limit:g}s at most",
            )
