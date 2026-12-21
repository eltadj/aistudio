"""Nano Banana 3 on fal, the default image model (ST-13; docs/plan.md, section 10).

Synchronous, like Muse Image 2 on fal:

    POST {run}/google/nano-banana-3        text only -> {"images": [...], "usage": {...}}
    POST {run}/google/nano-banana-3/edit   with input images (`image_urls`, the source first)

The model is framed by ratio, not by pixels: `aspect_ratio` (the picker's `ratio`; `auto` for
an edit or a variation, which keeps the source's frame), `resolution` (1K, 2K, 4K) and
`num_images` (1 to 4). `thinking_level` follows the picker's `thinking`. A mask goes as
`mask_url` (`image_urls[0]` is then the base image).

The prompt's `@ImageN` tags (the studio's own notation) are checked against the images sent,
then written `[image N]`, words the model reads in the order of `image_urls`.

Billed per token: the estimate comes from the `estimate` block of config/pricing.yaml (output
image tokens by resolution, input tokens per image and per character, reasoning tokens), and
the settlement from the `usage.cost` fal returns with each call (`FalBackend._keep_billing`).
"""

from __future__ import annotations

import re
from typing import Any

from studio_core.ir.lab import GenerationSpec
from studio_core.providers.base import ProviderRequest, ResolvedReferences
from studio_core.providers.fal_muse import FalMuseImageBackend
from studio_core.providers.muse_common import image_inputs

_TAG = re.compile(r"@Image(\d+)\b")
DEFAULT_RESOLUTION = "1K"


def model_prompt(prompt: str) -> str:
    """`@Image2` -> `[image 2]`: the order of `image_urls`, in words the model reads."""
    return _TAG.sub(lambda m: f"[image {m.group(1)}]", prompt)


class FalNanoBananaImageBackend(FalMuseImageBackend):
    """Implements ImageBackend for `fal.nano-banana-3` (generate, edit, variation)."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        inputs = image_inputs(self.caps, spec, refs)
        params = inputs.spec.params
        resolution = str(params.get("resolution") or DEFAULT_RESOLUTION)
        thinking = params.get("thinking")
        payload: dict[str, Any] = {"prompt": model_prompt(inputs.prompt)}
        if inputs.images:
            payload["image_urls"] = inputs.images
        if inputs.mask is not None:
            payload["mask_url"] = inputs.mask
        payload["num_images"] = inputs.spec.n_outputs
        # An edit or a variation keeps the source's frame; a new image takes the picker's.
        ratio = params.get("ratio") if spec.operator == "generate" else None
        payload["aspect_ratio"] = str(ratio) if ratio else "auto"
        payload["resolution"] = resolution
        if isinstance(thinking, str):
            payload["thinking_level"] = thinking
        if isinstance(params.get("seed"), int):
            payload["seed"] = params["seed"]
        payload["output_format"] = "png"
        endpoint = f"{self.model}/edit" if inputs.images else self.model
        body = {"endpoint": endpoint, "input": payload}
        self.check_schema(body)
        estimate = self._estimate(
            n=inputs.spec.n_outputs,
            resolution=resolution,
            prompt_chars=len(payload["prompt"]),
            images_in=len(inputs.images),
            thinking=thinking if isinstance(thinking, str) else None,
        )
        return ProviderRequest.of(self.backend_id, body, estimate)

    def _estimate(
        self, *, n: int, resolution: str, prompt_chars: int, images_in: int, thinking: str | None
    ) -> float:
        """Tokens expected for the call, priced at the day's rate (margin included, so the
        reservation covers the call). Without a price book: the catalogue's cost per image."""
        if self.prices is None or self.backend_id not in self.prices:
            return self.estimate_units(n)
        use = self.prices.expected_tokens(
            self.backend_id,
            images_out=n,
            resolution=resolution,
            prompt_chars=prompt_chars,
            images_in=images_in,
            thinking=thinking,
        )
        return float(self.prices.quote_tokens(self.backend_id, use).usd)
