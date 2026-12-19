"""M3-07: voice outputs become assets. A tts WAV is stored and probed; a voice design returns
N previews, each stored with the generated voice it names (docs/plan.md, hard rule 6)."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import pytest

from studio_core.assets import AssetService, S3ObjectStore, store_outputs
from studio_core.config import AssetsConfig, load_assets_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.media import MediaTools
from studio_core.providers.registry import load_capabilities
from tests.conftest import ROOT
from tests.factories import resolve, spec
from tests.vcr_replay import Recorder

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("ffprobe") is None, reason="voice outputs are probed"),
]

MEDIA = load_assets_config(ROOT / "config").media
CONFIG = AssetsConfig(max_upload_bytes=64 * 1024 * 1024, media=MEDIA)
CAPS = load_capabilities(ROOT / "config")
DESCRIPTION = "A small, raspy sock-puppet voice, nervous and fast, with a soft lisp."
LINE = "That's the sock! I told you it was the sock, Gus. Nobody listens to the sock."


def service(session: Any, store: S3ObjectStore) -> AssetService:
    return AssetService(session, store, CONFIG, presign_ttl_s=600, media=MediaTools(MEDIA))


def audio_spec(operator: str, backend_id: str, **kwargs: Any):  # type: ignore[no-untyped-def]
    return spec(media="audio", operator=operator, backend_id=backend_id, images=0, **kwargs)


async def test_a_voice_design_stores_its_n_previews(
    db: Database, object_store: S3ObjectStore, tmp_path: Path
) -> None:
    backend = CAPS.build("fake.audio")
    s = audio_spec("voice_design", "fake.audio", prompt=DESCRIPTION, params={}, n_outputs=3)
    request = backend.build(s, resolve(s))
    paths = await backend.run(request, tmp_path)
    async with db.session() as session:
        stored = await store_outputs(service(session, object_store), request, paths)
        ids = [a.asset.id for a in stored]
    assert len(stored) == 3
    async with db.session() as session:
        assets = [await session.get(models.Asset, i) for i in ids]
    voices = []
    for index, (asset, path) in enumerate(zip(assets, paths, strict=True)):
        assert asset is not None
        data = path.read_bytes()
        assert (asset.kind, asset.mime) == ("audio", "audio/wav")
        assert asset.sha256 == hashlib.sha256(data).hexdigest()
        assert await object_store.get_bytes(asset.storage_key) == data
        assert asset.duration_ms is not None and abs(asset.duration_ms - 4600) <= 5
        assert asset.meta["provider_output"] == {
            "backend_id": "fake.audio",
            "request_hash": request.request_hash,
            "index": index,
        }
        voices.append(asset.meta["voice"]["generated_voice_id"])
        assert asset.meta["voice"]["provider"] == "fake"
    assert len(set(voices)) == 3


async def test_an_elevenlabs_speech_is_stored_with_its_voice(
    db: Database, object_store: S3ObjectStore, tmp_path: Path
) -> None:
    backend = CAPS.build("elevenlabs.tts", api_key="test-key-not-a-secret")
    s = audio_spec("tts", "elevenlabs.tts", prompt=LINE, params={"voice_id": "mira0voice0tmp01"})
    request = backend.build(s, resolve(s))
    with Recorder("elevenlabs").cassette("tts_ok") as cassette:  # no request reaches the API
        paths = await backend.run(request, tmp_path)
    assert cassette.all_played
    async with db.session() as session:
        (stored,) = await store_outputs(service(session, object_store), request, paths)
    asset = stored.asset
    assert (asset.kind, asset.mime, asset.duration_ms) == ("audio", "audio/wav", 100)
    assert asset.meta["media"]["audio"]["codec"] == "pcm_s16le"
    assert asset.meta["voice"] == {
        "provider": "elevenlabs",
        "voice_id": "mira0voice0tmp01",
        "model_id": "eleven_multilingual_v2",
    }
    # Storing the same output again reuses the asset (content-addressed).
    async with db.session() as session:
        (again,) = await store_outputs(service(session, object_store), request, paths)
    assert stored.created and not again.created and again.asset.id == asset.id
