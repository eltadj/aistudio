"""Provider outputs copied into the object store as assets, as soon as they are written
(docs/plan.md, hard rule 6: Meta deletes its files after 30 days).

Each output becomes a content-addressed asset (probed: size, duration) whose `meta` says
where it came from: back end, request sha256 and output index. A voice output also keeps the
voice named in its WAV comment (`voice_id`, or the `generated_voice_id` of a preview), which
is what a chosen preview needs to become a saved voice.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from studio_core.assets.service import AssetService, StoredAsset
from studio_core.errors import InvalidInput
from studio_core.media.synth import voice_of
from studio_core.providers.base import ProviderRequest

MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".wav": "audio/wav",
}
# `clip_sha256`: the sound a designed voice spoke from (ADR 0010).
VOICE_KEYS = ("provider", "voice_id", "generated_voice_id", "clip_sha256", "model_id", "text")


def output_meta(req: ProviderRequest, index: int, data: bytes, mime: str) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "provider_output": {
            "backend_id": req.backend_id,
            "request_hash": req.request_hash,
            "index": index,
        }
    }
    if mime == "audio/wav" and (voice := voice_of(data)) is not None:
        meta["voice"] = {k: voice[k] for k in VOICE_KEYS if voice.get(k) is not None}
    return meta


async def store_outputs(
    assets: AssetService, req: ProviderRequest, paths: Sequence[Path]
) -> list[StoredAsset]:
    """Store the files a back end wrote for `req`, in output order."""
    stored = []
    for index, path in enumerate(paths):
        mime = MIME_BY_SUFFIX.get(path.suffix.lower())
        if mime is None:
            raise InvalidInput(f"unknown output type {path.name}", field="path")
        data = await asyncio.to_thread(path.read_bytes)
        stored.append(await assets.put(data, mime=mime, meta=output_meta(req, index, data, mime)))
    return stored
