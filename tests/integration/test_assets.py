"""M2-01: content-addressed storage. Same file sent twice = one asset."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from services.api.main import create_app
from studio_core.assets import AssetService, S3ObjectStore, UploadTicket
from studio_core.config import AssetsConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import InvalidInput, NotFound
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.integration

PNG = b"\x89PNG\r\n\x1a\n" + b"mira-anchor-front" * 64
CONFIG = AssetsConfig(max_upload_bytes=1024 * 1024)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def service(session: Any, store: S3ObjectStore) -> AssetService:
    return AssetService(session, store, CONFIG, presign_ttl_s=600)


async def send(ticket: UploadTicket, data: bytes, **header_overrides: str) -> httpx.Response:
    assert ticket.upload is not None
    headers = {**ticket.upload.headers, **header_overrides}
    async with httpx.AsyncClient() as client:
        return await client.request(
            ticket.upload.method, ticket.upload.url, content=data, headers=headers
        )


async def asset_count(db: Database) -> int:
    async with db.session() as s:
        return int((await s.execute(select(func.count()).select_from(models.Asset))).scalar_one())


async def test_same_file_sent_twice_is_one_asset(db: Database, object_store: S3ObjectStore) -> None:
    # Two clients start uploading the same file before either has finished.
    async with db.session() as s:
        first = await service(s, object_store).begin_upload(
            sha256=sha(PNG), mime="image/png", size=len(PNG)
        )
        second = await service(s, object_store).begin_upload(
            sha256=sha(PNG), mime="image/png", size=len(PNG)
        )
    assert not first.deduplicated and not second.deduplicated
    assert first.upload_id != second.upload_id
    for ticket in (first, second):
        r = await send(ticket, PNG)
        assert r.status_code == 200, r.text

    async with db.session() as s:
        stored = await service(s, object_store).complete_upload(first.upload_id)  # type: ignore[arg-type]
    async with db.session() as s:
        again = await service(s, object_store).complete_upload(second.upload_id)  # type: ignore[arg-type]
    assert stored.created and not again.created
    assert again.asset.id == stored.asset.id
    assert await asset_count(db) == 1

    asset = stored.asset
    assert (asset.sha256, asset.kind, asset.mime, asset.bytes) == (
        sha(PNG),
        "image",
        "image/png",
        len(PNG),
    )
    assert asset.storage_key == f"cas/sha256/{sha(PNG)[:2]}/{sha(PNG)[2:4]}/{sha(PNG)}.png"
    assert await object_store.sha256(asset.storage_key) == (sha(PNG), len(PNG))
    # Staging copies are gone once finalised.
    assert await object_store.head(f"uploads/{first.upload_id}") is None
    assert await object_store.head(f"uploads/{second.upload_id}") is None

    # A third attempt is answered without any upload at all.
    async with db.session() as s:
        third = await service(s, object_store).begin_upload(
            sha256=sha(PNG), mime="image/png", size=len(PNG)
        )
    assert third.deduplicated and third.upload is None
    assert third.asset is not None and third.asset.id == asset.id


async def test_server_side_put_deduplicates_with_uploads(
    db: Database, object_store: S3ObjectStore
) -> None:
    video = b"\x00\x00\x00\x18ftypmp42" + b"take-0001" * 100
    async with db.session() as s:
        first = await service(s, object_store).put(
            video, mime="video/mp4", meta={"take": "ep14.sh04.t1"}
        )
    async with db.session() as s:
        second = await service(s, object_store).put(video, mime="video/mp4")
        ticket = await service(s, object_store).begin_upload(
            sha256=sha(video), mime="video/mp4", size=len(video)
        )
    assert first.created and not second.created
    assert second.asset.id == first.asset.id
    assert first.asset.meta == {"take": "ep14.sh04.t1"}
    assert ticket.deduplicated and ticket.asset is not None and ticket.asset.id == first.asset.id
    assert await asset_count(db) == 1


async def test_hash_mismatch_is_rejected_and_nothing_is_stored(
    db: Database, object_store: S3ObjectStore
) -> None:
    other = b"\x89PNG\r\n\x1a\n" + b"gus-side-view!!!!" * 64  # same length, other bytes
    assert len(other) == len(PNG)
    async with db.session() as s:
        ticket = await service(s, object_store).begin_upload(
            sha256=sha(PNG), mime="image/png", size=len(PNG)
        )
    assert (await send(ticket, other)).status_code == 200
    async with db.session() as s:
        with pytest.raises(InvalidInput) as err:
            await service(s, object_store).complete_upload(ticket.upload_id)  # type: ignore[arg-type]
    assert err.value.extra["expected_sha256"] == sha(PNG)
    assert err.value.extra["actual_sha256"] == sha(other)
    assert await object_store.head(f"uploads/{ticket.upload_id}") is None
    assert await asset_count(db) == 0


async def test_declared_size_must_match(db: Database, object_store: S3ObjectStore) -> None:
    async with db.session() as s:
        ticket = await service(s, object_store).begin_upload(
            sha256=sha(PNG), mime="image/png", size=10
        )
    assert (await send(ticket, PNG)).status_code == 200
    async with db.session() as s:
        with pytest.raises(InvalidInput, match="declared"):
            await service(s, object_store).complete_upload(ticket.upload_id)  # type: ignore[arg-type]
    assert await asset_count(db) == 0


async def test_signed_headers_cannot_be_changed(db: Database, object_store: S3ObjectStore) -> None:
    async with db.session() as s:
        ticket = await service(s, object_store).begin_upload(
            sha256=sha(PNG), mime="image/png", size=len(PNG)
        )
    forged = await send(ticket, PNG, **{"x-amz-meta-sha256": "0" * 64})
    assert forged.status_code in (400, 403)
    retyped = await send(ticket, PNG, **{"Content-Type": "text/html"})
    assert retyped.status_code in (400, 403)
    assert await object_store.head(f"uploads/{ticket.upload_id}") is None


async def test_upload_validation(db: Database, object_store: S3ObjectStore) -> None:
    async with db.session() as s:
        svc = service(s, object_store)
        with pytest.raises(InvalidInput, match="limit"):
            await svc.begin_upload(
                sha256=sha(PNG), mime="image/png", size=CONFIG.max_upload_bytes + 1
            )
        with pytest.raises(InvalidInput, match="sha256"):
            await svc.begin_upload(sha256="xyz", mime="image/png", size=10)
        with pytest.raises(InvalidInput, match="kind"):
            await svc.begin_upload(sha256=sha(PNG), mime="application/octet-stream", size=10)
        with pytest.raises(NotFound):
            await svc.complete_upload(uuid.uuid4())


async def test_read_url_serves_the_bytes(db: Database, object_store: S3ObjectStore) -> None:
    async with db.session() as s:
        stored = await service(s, object_store).put(PNG, mime="image/png")
        url, expires_at = await service(s, object_store).read_url(stored.asset.id, ttl_s=60)
    async with httpx.AsyncClient() as client:
        r = await client.get(url)
    assert r.status_code == 200 and r.content == PNG
    assert r.headers["content-type"] == "image/png"
    assert expires_at > stored.asset.created_at


# ------------------------------------------------------------------ API
@pytest.fixture
async def api(
    db: Database, migrated_url: str, object_store: S3ObjectStore
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings=make_settings(migrated_url), db=db, store=object_store)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test/api/v1",
        headers={"Authorization": f"Bearer {make_token()}"},
    ) as client:
        yield client


async def test_api_upload_flow(api: httpx.AsyncClient) -> None:
    body = {"sha256": sha(PNG), "mime": "image/png", "bytes": len(PNG)}
    r = await api.post("/assets/uploads", json=body)
    assert r.status_code == 200, r.text
    ticket = r.json()
    assert ticket["deduplicated"] is False and ticket["asset"] is None
    upload = ticket["upload"]
    assert upload["method"] == "PUT" and upload["headers"]["x-amz-meta-sha256"] == sha(PNG)

    async with httpx.AsyncClient() as raw:
        put = await raw.put(upload["url"], content=PNG, headers=upload["headers"])
    assert put.status_code == 200, put.text

    path = f"/assets/uploads/{ticket['upload_id']}/complete"
    done = await api.post(path, headers={"Idempotency-Key": "complete-1"})
    assert done.status_code == 200, done.text
    asset = done.json()["asset"]
    assert done.json()["deduplicated"] is False
    assert (asset["sha256"], asset["kind"], asset["bytes"]) == (sha(PNG), "image", len(PNG))
    assert "storage_key" not in asset

    # A retried completion replays the stored answer; without the key the upload is gone.
    replay = await api.post(path, headers={"Idempotency-Key": "complete-1"})
    assert replay.status_code == 200 and replay.json() == done.json()
    assert replay.headers["Idempotency-Replayed"] == "true"
    gone = await api.post(path)
    assert gone.status_code == 404
    assert gone.headers["content-type"].startswith("application/problem+json")

    # Same file again: nothing to send.
    again = await api.post("/assets/uploads", json=body)
    assert again.status_code == 200
    assert again.json()["deduplicated"] is True and again.json()["asset"]["id"] == asset["id"]
    assert again.json()["upload"] is None

    read = await api.get(f"/assets/{asset['id']}")
    assert read.status_code == 200 and read.json() == asset
    redirect = await api.get(f"/assets/{asset['id']}/content", follow_redirects=False)
    assert redirect.status_code == 307
    async with httpx.AsyncClient() as raw:
        shown = await raw.get(redirect.headers["location"])
        assert shown.content == PNG and "content-disposition" not in shown.headers
    # A download (ST-18): the same bytes, saved under the kind and the start of the hash.
    saved = await api.get(
        f"/assets/{asset['id']}/content", params={"download": "true"}, follow_redirects=False
    )
    assert saved.status_code == 307
    async with httpx.AsyncClient() as raw:
        file = await raw.get(saved.headers["location"])
    assert file.content == PNG
    assert file.headers["content-disposition"] == (
        f'attachment; filename="image-{sha(PNG)[:12]}.png"'
    )
    link = await api.get(f"/assets/{asset['id']}/url", params={"ttl_s": 120})
    assert link.status_code == 200
    async with httpx.AsyncClient() as raw:
        assert (await raw.get(link.json()["url"])).content == PNG


async def test_api_rejects_bad_uploads(api: httpx.AsyncClient) -> None:
    r = await api.post("/assets/uploads", json={"sha256": "nope", "mime": "image/png", "bytes": 3})
    assert r.status_code == 422
    r = await api.post(
        "/assets/uploads", json={"sha256": sha(PNG), "mime": "image/png", "bytes": 10 * 1024**3}
    )
    assert r.status_code == 422 and r.json()["code"] == "invalid_input"
    r = await api.get(f"/assets/{uuid.uuid4()}")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    unauthenticated = await api.post(
        "/assets/uploads",
        json={"sha256": sha(PNG), "mime": "image/png", "bytes": 3},
        headers={"Authorization": ""},
    )
    assert unauthenticated.status_code == 401
