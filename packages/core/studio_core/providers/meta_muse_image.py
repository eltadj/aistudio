"""Muse Image 2 through the Meta Model API: OpenAI Images-compatible endpoints (docs/plan.md,
section 10).

    POST /v1/images/generations  {model, prompt, n, size}               no input image
    POST /v1/images/edits        {model, prompt, images, mask?, n, size} 1 to 10 input images

The call is synchronous and answers {"data": [{"b64_json"} | {"url"}, ...]}: one file is
written per output. `build(spec, refs)` gives `ProviderRequest.body` = {"endpoint", "input"}:
the endpoint is part of the exact request (and of its sha256), only `input` is sent.

- generate: the spec's prompt; its image references go as `images` (then /images/edits);
- edit and variation: the source image goes first, so it is @Image1 and the spec's own image
  tags shift by one; a variation is worded as such (no prompt needed);
- a region goes as `mask` when the model supports masks, otherwise as words in the
  instruction (`region_fallback`). Sides are multiples of 16 within the pixel range of
  `image_sizes`; 1 to 10 outputs.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from studio_core.errors import ProviderError
from studio_core.ir.lab import GenerationSpec
from studio_core.logging import get_logger
from studio_core.providers.base import (
    ErrorCode,
    ProviderRequest,
    ResolvedReferences,
    provider_exception,
)
from studio_core.providers.meta_api import MetaApiBackend
from studio_core.providers.muse_common import check_tag_counts, image_call, output_stem

GENERATIONS = "/images/generations"
EDITS = "/images/edits"

log = get_logger("providers.meta_muse_image")


def check_image_tags(body: Mapping[str, Any]) -> None:
    """Every @ImageN of the input's prompt must have its input image."""
    payload = body.get("input") or {}
    check_tag_counts(str(payload.get("prompt", "")), {"Image": len(payload.get("images") or [])})


class MetaMuseImageBackend(MetaApiBackend):
    """Implements ImageBackend for `meta.muse-image-2`."""

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest:
        """generate, edit or variation (docs/plan.md, section 10)."""
        call = image_call(self.caps, spec, refs)
        payload: dict[str, Any] = {"model": self.caps.model, "prompt": call.prompt}
        if call.images:
            payload["images"] = [{"image_url": url} for url in call.images]
        if call.mask is not None:
            payload["mask"] = {"image_url": call.mask}
        payload["n"] = call.n
        payload["size"] = f"{call.width}x{call.height}"
        if self.safety_identifier:
            payload["safety_identifier"] = self.safety_identifier
        body = {"endpoint": EDITS if call.images else GENERATIONS, "input": payload}
        check_image_tags(body)
        return ProviderRequest.of(self.backend_id, body, self.estimate_units(call.n))

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]:
        """Send the request and write one file per returned image (copied at once)."""
        if req.backend_id != self.backend_id:
            raise provider_exception(ErrorCode.INVALID, f"request built for {req.backend_id}")
        endpoint = str(req.body.get("endpoint", ""))
        if endpoint not in (GENERATIONS, EDITS):
            raise provider_exception(ErrorCode.INVALID, f"unknown endpoint {endpoint!r}")
        check_image_tags(req.body)
        response = await self.send(
            "POST",
            self.url(endpoint),
            self._headers,
            json=req.body["input"],
            timeout=self.caps.timeout_s,
        )
        data = response.json()
        items = data.get("data") if isinstance(data, Mapping) else None
        if not isinstance(items, list) or not items:
            raise ProviderError(f"{self.backend_id}: no image in the response")
        paths = []
        for index, item in enumerate(items):
            stem = output_stem(req, index)
            encoded = item.get("b64_json") if isinstance(item, Mapping) else None
            url = item.get("url") if isinstance(item, Mapping) else None
            if isinstance(encoded, str) and encoded:
                try:
                    raw = base64.b64decode(encoded, validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise ProviderError(
                        f"{self.backend_id}: output {index + 1} is not base64"
                    ) from exc
                paths.append(await self.save_image(raw, dest_dir, stem))
            elif isinstance(url, str) and url.startswith("https://"):
                paths.append(await self.fetch_image(url, dest_dir, stem))
            else:
                raise ProviderError(f"{self.backend_id}: output {index + 1} has no image")
        expected = req.body["input"].get("n")
        if expected != len(paths):
            log.warning(
                "provider.output_count",
                backend=self.backend_id,
                expected=expected,
                received=len(paths),
                request_hash=req.request_hash,
            )
        return paths
