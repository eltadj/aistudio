"""D-04: the public door where Zernio says what became of a post."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from services.api.main import create_app
from services.worker.main import studio_deps
from studio_core.assets import ObjectStore
from studio_core.config import load_distribution_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.deps import StudioDeps
from studio_core.distribution import signed
from studio_core.distribution.fake import FakeNetworks
from studio_core.distribution.publishers import Publishers
from tests.conftest import ROOT, make_settings
from tests.released import released

pytestmark = pytest.mark.integration
SECRET = "whsec_c3R1ZGlvLXN0dWRpby1zdHVkaW8tc3R1ZGlv"
DOOR = "/distribution/webhooks/zernio"


@dataclass
class Door:
    api: httpx.AsyncClient  # without a token: Zernio has none
    deps: StudioDeps
    world: FakeNetworks
    publication: uuid.UUID

    async def knock(
        self, body: dict[str, Any], *, message: str = "evt_1", at: datetime | None = None
    ) -> httpx.Response:
        raw = json.dumps(body).encode()
        stamp = str(int((at or datetime.now(UTC)).timestamp()))
        return await self.api.post(
            DOOR,
            content=raw,
            headers={
                "webhook-id": message,
                "webhook-timestamp": stamp,
                "webhook-signature": signed.signature(SecretStr(SECRET), message, stamp, raw),
            },
        )

    async def row(self) -> models.Publication:
        async with self.deps.db.session() as s:
            return await s.get_one(models.Publication, self.publication)

    async def heard(self) -> int:
        async with self.deps.db.session() as s:
            e = models.PublicationEvent
            count = await s.scalar(
                select(func.count()).select_from(e).where(e.external_id.is_not(None))
            )
            return count or 0


def about(status: str, *, key: str = "studio-1", **leg: Any) -> dict[str, Any]:
    return {
        "id": "evt_1",
        "type": f"post.{status}",
        "apiVersion": 2,
        "data": {
            "object": {
                "id": "post-9",
                "status": status,
                "externalId": key,
                "platforms": [{"platform": "youtube", "status": status, **leg}],
            }
        },
    }


@pytest.fixture
async def door(
    db: Database, migrated_url: str, object_store: ObjectStore, tmp_path: Path
) -> AsyncIterator[Door]:
    world = FakeNetworks.demo()
    publishers = Publishers(load_distribution_config(ROOT / "config"), fakes=world)
    settings = make_settings(migrated_url, zernio_webhook_secret=SECRET)
    app = create_app(settings=settings, db=db, store=object_store, publishers=publishers)
    deps = studio_deps(settings, db, object_store, publishers=publishers)
    episode_id = await released(deps, tmp_path)
    await deps.accounts().check("zernio")
    async with db.session() as s:
        account = await s.scalar(
            select(models.DistributionAccount).where(
                models.DistributionAccount.network == "youtube"
            )
        )
        episode = await s.get_one(models.Episode, episode_id)
        series = await s.get_one(models.Series, episode.series_id)
        film = await s.get_one(models.Asset, uuid.UUID(episode.build["release"]["files"]["direct"]))
        assert account is not None
        row = models.Publication(
            universe_id=series.universe_id,
            episode_id=episode_id,
            account_id=account.id,
            file_key="direct",
            asset_id=film.id,
            file_sha256=film.sha256,
            title="Le phare",
            state="sent",
            key="studio-1",
            confirmed_hash="c" * 64,
            created_by="creator@example.com",
        )
        s.add(row)
        await s.flush()
        publication = row.id
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1"
    ) as client:
        yield Door(client, deps, world, publication)


async def test_a_post_is_published(door: Door) -> None:
    body = about(
        "published",
        publishedAt="2026-12-27T18:00:00.000Z",
        platformPostUrl="https://youtube.com/shorts/abc",
    )
    assert (await door.knock(body)).status_code == 204
    row = await door.row()
    assert (row.state, row.url, row.external_ref) == (
        "published",
        "https://youtube.com/shorts/abc",
        "post-9",
    )
    assert row.published_at == datetime(2026, 12, 27, 18, 0, tzinfo=UTC)


async def test_a_message_received_twice_counts_once(door: Door) -> None:
    body = about("failed", error={"message": "Refusé", "category": "user_content"})
    assert (await door.knock(body)).status_code == 204
    assert (await door.knock(body)).status_code == 204
    row = await door.row()
    assert (row.state, row.problem) == ("failed", {"error": "refused", "said": "Refusé"})
    assert await door.heard() == 1
    async with door.deps.db.session() as s:
        e = models.PublicationEvent
        states = await s.scalars(
            select(e.data["state"].astext).where(e.publication_id == row.id, e.kind == "state")
        )
        assert states.all() == ["failed"]


async def test_a_late_message_never_goes_back(door: Door) -> None:
    done = about("published", platformPostUrl="https://youtube.com/shorts/abc")
    await door.knock(done)
    late = about("failed", error={"message": "Refusé", "category": "user_content"})
    assert (await door.knock(late, message="evt_2")).status_code == 204
    assert (await door.row()).state == "published"


async def test_nobody_else_is_heard(door: Door) -> None:
    body = about("published", platformPostUrl="https://youtube.com/shorts/abc")
    unsigned = await door.api.post(DOOR, json=body)
    assert (unsigned.status_code, unsigned.json()["code"]) == (401, "bad_signature")
    old = await door.knock(body, at=datetime.now(UTC) - timedelta(minutes=10))
    assert old.status_code == 401
    big = await door.api.post(DOOR, content=b"x" * 300_000)
    assert big.status_code == 422
    assert (await door.row()).state == "sent"
    assert await door.heard() == 0


async def test_a_post_of_somebody_else_changes_nothing(door: Door) -> None:
    body = about("published", key="another")
    assert (await door.knock(body)).status_code == 204
    assert (await door.row()).state == "sent"


async def test_a_lost_account_is_read_again_at_the_service(door: Door) -> None:
    door.world.set_state("youtube", "reconnect")
    body = {"id": "evt_1", "type": "account.disconnected", "data": {"object": {"id": "x"}}}
    assert (await door.knock(body)).status_code == 204
    async with door.deps.db.session() as s:
        accounts = {a.network: a.state for a in await door.deps.accounts().all(s)}
    assert accounts == {"youtube": "reconnect", "facebook": "connected"}


async def test_without_a_secret_there_is_no_door(
    db: Database, migrated_url: str, object_store: ObjectStore
) -> None:
    app = create_app(settings=make_settings(migrated_url), db=db, store=object_store)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1"
    ) as client:
        assert (await client.post(DOOR, json={})).status_code == 404
