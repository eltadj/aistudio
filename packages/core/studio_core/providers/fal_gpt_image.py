"""GPT Image 2.6 (OpenAI) on fal: two of the image models a person picks (ST-34, ADR 0021).

Flare is the quick one, Sunburst takes longer over details: same inputs, same price, the
catalogue's `model` tells them apart. Synchronous, like the other image models on fal:

    POST {run}/{model}/text-to-image   text only -> {"images": [...]}
    POST {run}/{model}/edit            with input images (`image_urls`, the source first)

`quality` (low to max) makes the price; `reasoning_effort` follows the picker's `thinking`. The
model draws at any size: the picker's `ratio` and `resolution` become exact pixels (`frame`), an
edit or a variation keeps the size of its source, so that a mask stays on its image. White marks
what changes on a mask, as in the studio. There is no seed.

The prompt's `@ImageN` tags are checked against the images sent, then written `[image N]`.

Billed per token, and fal does not say what a call cost: the estimate of config/pricing.yaml
(tokens by size and quality) is what is settled.
"""

from __future__ import annotations

import math
from typing import Any

from studio_core.ir.lab import GenerationSpec
from studio_core.providers.base import (
    ErrorCode,
    ProviderRequest,
    ResolvedImage,
    ResolvedReferences,
    provider_exception,
)
from studio_core.providers.fal_muse import FalMuseImageBackend
from studio_core.providers.fal_nano_banana import model_prompt
from studio_core.providers.muse_common import image_inputs

# What fal accepts: sides in multiples of 16, none over 3840, at most three times the other,
# and this many pixels.
STEP = 16
MAX_SIDE = 3840
MAX_STRETCH = 3
MIN_PIXELS = 655_360
MAX_PIXELS = 8_294_400
# The most pixels of each resolution.
PIXELS = {"1K": 1024 * 1024, "2K": 2048 * 2048, "4K": MAX_PIXELS}
DEFAULT_RATIO, DEFAULT_RESOLUTION = "3:4", "1K"
DEFAULT_QUALITY = DEFAULT_THINKING = "high"  # what fal does when nothing is said


def frame(ratio: str, resolution: str) -> tuple[int, int]:
    """The largest picture of exactly this ratio within the resolution."""
    w, h = (int(side) for side in ratio.split(":"))
    shared = math.gcd(w, h)
    w, h = w // shared * STEP, h // shared * STEP
    times = min(math.isqrt(PIXELS[resolution] // (w * h)), MAX_SIDE // max(w, h))
    return w * times, h * times


def keep_size(width: int, height: int) -> tuple[int, int]:
    """The size of a source, or the closest one the model draws."""
    pixels = width * height
    scale = max(1.0, math.sqrt(MIN_PIXELS / pixels))
    scale = min(scale, math.sqrt(MAX_PIXELS / pixels), MAX_SIDE / max(width, height))
    for near in (round, math.ceil, math.floor):
        w, h = (max(1, near(side * scale / STEP)) * STEP for side in (width, height))
        if (
            MIN_PIXELS <= w * h <= MAX_PIXELS
            and max(w, h) <= MAX_SIDE
            and max(w, h) <= MAX_STRETCH * min(w, h)
        ):
            return w, h
    raise provider_exception(
        ErrorCode.INVALID, f"this model draws no {width}x{height} image: 3:1 at most"
    )


class FalGptImageBackend(FalMuseImageBackend):
    """Implements ImageBackend for `fal.gpt-image-2.6-*` (generate, edit, variation)."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        inputs = image_inputs(self.caps, spec, refs)
        params = inputs.spec.params
        quality = str(params.get("quality") or DEFAULT_QUALITY)
        thinking = str(params.get("thinking") or DEFAULT_THINKING)
        if spec.operator != "generate" and isinstance(refs.source, ResolvedImage):
            width, height = keep_size(refs.source.width, refs.source.height)
        else:
            resolution = str(params.get("resolution") or DEFAULT_RESOLUTION)
            if resolution not in PIXELS:
                raise provider_exception(
                    ErrorCode.INVALID, f"{self.backend_id}: unknown resolution {resolution}"
                )
            width, height = frame(str(params.get("ratio") or DEFAULT_RATIO), resolution)
        payload: dict[str, Any] = {"prompt": model_prompt(inputs.prompt)}
        if inputs.images:
            payload["image_urls"] = inputs.images
        if inputs.mask is not None:
            payload["mask_url"] = inputs.mask
        payload["image_size"] = {"width": width, "height": height}
        payload["quality"] = quality
        payload["reasoning_effort"] = thinking
        payload["num_images"] = inputs.spec.n_outputs
        payload["output_format"] = "png"
        endpoint = f"{self.model}/{'edit' if inputs.images else 'text-to-image'}"
        body = {"endpoint": endpoint, "input": payload}
        self.check_schema(body)
        return ProviderRequest.of(
            self.backend_id,
            body,
            self._estimate(
                n=inputs.spec.n_outputs,
                size=(width, height),
                quality=quality,
                thinking=thinking,
                prompt_chars=len(payload["prompt"]),
                images_in=len(inputs.images),
            ),
        )

    def _estimate(
        self,
        *,
        n: int,
        size: tuple[int, int],
        quality: str,
        thinking: str,
        prompt_chars: int,
        images_in: int,
    ) -> float:
        """Tokens expected for the call at the day's rate, margin included. Without a price
        book: the catalogue's cost per image."""
        if self.prices is None or self.backend_id not in self.prices:
            return self.estimate_units(n)
        use = self.prices.expected_tokens(
            self.backend_id,
            images_out=n,
            size=size,
            quality=quality,
            thinking=thinking,
            prompt_chars=prompt_chars,
            images_in=images_in,
        )
        return float(self.prices.quote_tokens(self.backend_id, use).usd)
