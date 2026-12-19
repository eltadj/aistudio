"""M2-02: media probe and thumbnails. Dimensions, duration and fps recorded; thumbnail created."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from studio_core.assets import AssetService, S3ObjectStore
from studio_core.config import AssetsConfig, MediaConfig, load_assets_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.media import MediaTools
from tests.conftest import ROOT

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
        reason="media tests need ffmpeg and ffprobe",
    ),
]

MEDIA = load_assets_config(ROOT / "config").media
CONFIG = AssetsConfig(max_upload_bytes=64 * 1024 * 1024, media=MEDIA)


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], check=True)


@pytest.fixture(scope="session")
def samples(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("media")
    files = {
        "clip": d / "clip.mp4",
        "halves": d / "halves.mp4",
        "portrait": d / "portrait.png",
        "small": d / "small.png",
        "tone": d / "tone.wav",
    }
    # 720x1280 at 24 fps for 2 s, with a sine on the soundtrack.
    ffmpeg(
        *("-f", "lavfi", "-i", "testsrc=size=720x1280:rate=24:duration=2"),
        *("-f", "lavfi", "-i", "sine=frequency=440:duration=2"),
        *("-c:v", "mpeg4", "-q:v", "5", "-c:a", "aac", "-shortest", str(files["clip"])),
    )
    # Red for 0.6 s then blue for 1.4 s: the middle frame (1.0 s) is blue.
    ffmpeg(
        *("-f", "lavfi", "-i", "color=c=red:size=64x64:rate=25:duration=0.6"),
        *("-f", "lavfi", "-i", "color=c=blue:size=64x64:rate=25:duration=1.4"),
        *("-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]"),
        *("-c:v", "mpeg4", "-q:v", "2", str(files["halves"])),
    )
    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=1024x1536:rate=1",
        "-frames:v",
        "1",
        str(files["portrait"]),
    )
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc=size=200x100:rate=1", "-frames:v", "1", str(files["small"])
    )
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=1.5", str(files["tone"]))
    return files


def service(session: Any, store: S3ObjectStore) -> AssetService:
    return AssetService(session, store, CONFIG, presign_ttl_s=600, media=MediaTools(MEDIA))


def center_rgb(jpeg: bytes) -> tuple[int, int, int]:
    out = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            "pipe:0",
            "-vf",
            "scale=1:1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        input=jpeg,
        capture_output=True,
        check=True,
    ).stdout
    return out[0], out[1], out[2]


async def test_probe_reads_generated_files(samples: dict[str, Path]) -> None:
    tools = MediaTools(MEDIA)
    clip = await tools.probe(samples["clip"])
    assert (clip.width, clip.height, clip.fps) == (720, 1280, Decimal("24"))
    assert clip.duration_ms is not None and abs(clip.duration_ms - 2000) <= 50
    assert clip.has_audio and clip.audio_codec == "aac"
    still = await tools.probe(samples["portrait"])
    assert (still.width, still.height, still.duration_ms, still.fps) == (1024, 1536, None, None)
    tone = await tools.probe(samples["tone"])
    assert not tone.has_video and tone.duration_ms == 1500


async def test_video_asset_gets_dimensions_duration_fps_and_thumbnail(
    db: Database, object_store: S3ObjectStore, samples: dict[str, Path]
) -> None:
    async with db.session() as s:
        stored = await service(s, object_store).put(samples["clip"].read_bytes(), mime="video/mp4")
        asset_id = stored.asset.id
    async with db.session() as s:
        asset = await s.get(models.Asset, asset_id)
        assert asset is not None
        assert (asset.width, asset.height, asset.fps) == (720, 1280, Decimal("24.000"))
        assert asset.duration_ms is not None and abs(asset.duration_ms - 2000) <= 50
        assert asset.meta["media"]["audio"]["codec"] == "aac"
        assert "media_error" not in asset.meta
        thumb = await s.get(models.Asset, uuid.UUID(asset.meta["thumbnail_asset_id"]))
        assert thumb is not None
        assert (thumb.kind, thumb.mime, thumb.meta) == (
            "image",
            "image/jpeg",
            {"derived": "thumbnail"},
        )
        # Fitted in the configured square, aspect ratio kept.
        assert (thumb.width, thumb.height) == (
            MEDIA.thumbnail_max_px * 720 // 1280,
            MEDIA.thumbnail_max_px,
        )
        data = await object_store.get_bytes(thumb.storage_key)
        assert data[:2] == b"\xff\xd8" and hashlib.sha256(data).hexdigest() == thumb.sha256


async def test_thumbnail_is_the_middle_frame(
    db: Database, object_store: S3ObjectStore, samples: dict[str, Path]
) -> None:
    async with db.session() as s:
        stored = await service(s, object_store).put(
            samples["halves"].read_bytes(), mime="video/mp4"
        )
        thumb = await s.get(models.Asset, uuid.UUID(stored.asset.meta["thumbnail_asset_id"]))
        assert thumb is not None
        r, g, b = center_rgb(await object_store.get_bytes(thumb.storage_key))
    assert b > 200 and r < 60, (r, g, b)


async def test_images_and_audio(
    db: Database, object_store: S3ObjectStore, samples: dict[str, Path]
) -> None:
    async with db.session() as s:
        svc = service(s, object_store)
        portrait = (await svc.put(samples["portrait"].read_bytes(), mime="image/png")).asset
        small = (await svc.put(samples["small"].read_bytes(), mime="image/png")).asset
        tone = (await svc.put(samples["tone"].read_bytes(), mime="audio/wav")).asset
        thumbs = {
            a.id: await s.get(models.Asset, uuid.UUID(a.meta["thumbnail_asset_id"]))
            for a in (portrait, small)
        }
    assert (portrait.width, portrait.height, portrait.duration_ms, portrait.fps) == (
        1024,
        1536,
        None,
        None,
    )
    side = MEDIA.thumbnail_max_px
    assert (thumbs[portrait.id].width, thumbs[portrait.id].height) == (side * 1024 // 1536, side)  # type: ignore[union-attr]
    assert (thumbs[small.id].width, thumbs[small.id].height) == (200, 100)  # type: ignore[union-attr]  # not enlarged
    assert tone.duration_ms == 1500 and tone.width is None
    assert (
        "thumbnail_asset_id" not in tone.meta
        and tone.meta["media"]["audio"]["codec"] == "pcm_s16le"
    )


async def test_presigned_upload_is_probed(
    db: Database, object_store: S3ObjectStore, samples: dict[str, Path]
) -> None:
    data = samples["clip"].read_bytes()
    async with db.session() as s:
        ticket = await service(s, object_store).begin_upload(
            sha256=hashlib.sha256(data).hexdigest(), mime="video/mp4", size=len(data)
        )
    assert ticket.upload is not None
    async with httpx.AsyncClient() as client:
        r = await client.put(ticket.upload.url, content=data, headers=ticket.upload.headers)
    assert r.status_code == 200
    async with db.session() as s:
        stored = await service(s, object_store).complete_upload(ticket.upload_id)  # type: ignore[arg-type]
    assert stored.created
    assert (stored.asset.width, stored.asset.height, stored.asset.fps) == (720, 1280, Decimal("24"))
    assert stored.asset.meta.get("thumbnail_asset_id")


async def test_unreadable_media_is_kept_with_the_error(
    db: Database, object_store: S3ObjectStore
) -> None:
    async with db.session() as s:
        stored = await service(s, object_store).put(b"not a video at all" * 10, mime="video/mp4")
    assert stored.created and stored.asset.width is None
    assert "media_error" in stored.asset.meta and "thumbnail_asset_id" not in stored.asset.meta


async def test_missing_ffmpeg_is_reported_not_fatal(
    db: Database, object_store: S3ObjectStore, samples: dict[str, Path]
) -> None:
    broken = MediaConfig(ffprobe="/nonexistent/ffprobe", ffmpeg="/nonexistent/ffmpeg")
    async with db.session() as s:
        svc = AssetService(s, object_store, CONFIG, presign_ttl_s=600, media=MediaTools(broken))
        stored = await svc.put(samples["small"].read_bytes(), mime="image/png")
        assert "not installed" in stored.asset.meta["media_error"]
        # A later analysis with working tools fills the columns in.
        svc.media = MediaTools(MEDIA)
        asset = await svc.analyze(stored.asset.id)
    assert (asset.width, asset.height) == (200, 100)
    assert "media_error" not in asset.meta and asset.meta.get("thumbnail_asset_id")


async def test_api_returns_dimensions_and_thumbnail(
    db: Database, migrated_url: str, object_store: S3ObjectStore, samples: dict[str, Path]
) -> None:
    from services.api.main import create_app
    from tests.conftest import make_settings, make_token

    app = create_app(settings=make_settings(migrated_url), db=db, store=object_store)
    data = samples["portrait"].read_bytes()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test/api/v1",
        headers={"Authorization": f"Bearer {make_token()}"},
    ) as api:
        body = {"sha256": hashlib.sha256(data).hexdigest(), "mime": "image/png", "bytes": len(data)}
        ticket = (await api.post("/assets/uploads", json=body)).json()
        async with httpx.AsyncClient() as raw:
            put = await raw.put(
                ticket["upload"]["url"], content=data, headers=ticket["upload"]["headers"]
            )
        assert put.status_code == 200
        done = await api.post(f"/assets/uploads/{ticket['upload_id']}/complete")
        assert done.status_code == 200, done.text
        asset = done.json()["asset"]
        assert (asset["width"], asset["height"], asset["fps"]) == (1024, 1536, None)
        thumb = await api.get(f"/assets/{asset['thumbnail_asset_id']}")
        assert thumb.status_code == 200
        assert thumb.json()["mime"] == "image/jpeg" and thumb.json()["thumbnail_asset_id"] is None
