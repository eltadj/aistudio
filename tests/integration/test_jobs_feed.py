"""ST-02: the stream ends by itself before the console's proxy limit, and GET /jobs gives the
jobs drawer the real state of each generation on every (re)connection."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from services.api.main import create_app
from services.api.routers.stream import sse_events
from studio_core.config import StreamConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.realtime import RealtimeHub
from tests.conftest import TEST_USER, make_settings, make_token

pytestmark = pytest.mark.integration


async def test_a_stream_ends_by_itself_after_its_maximum_duration(migrated_url: str) -> None:
    hub = RealtimeHub(migrated_url)
    try:
        config = StreamConfig(max_s=0.6, heartbeat_s=0.25, retry_ms=1000)
        started = asyncio.get_running_loop().time()
        chunks = [c async for c in sse_events(hub, None, config)]
        elapsed = asyncio.get_running_loop().time() - started
        assert chunks[0].startswith("retry: 1000\nevent: ready")
        assert ": ping\n\n" in chunks
        assert 0.55 <= elapsed < 2.0
        # The subscription ends with the stream.
        assert hub.subscriber_count == 0
    finally:
        await hub.stop()


def spec(n: int = 1) -> dict[str, object]:
    return {
        "media": "image",
        "operator": "generate",
        "backend_id": "fake.image",
        "prompt": "a night watchman in the rain",
        "n_outputs": n,
    }


async def make_generation(
    db: Database,
    universe_id: uuid.UUID,
    status: str,
    *,
    age: timedelta = timedelta(0),
    exploration_id: uuid.UUID | None = None,
    error: dict[str, object] | None = None,
    n: int = 1,
) -> uuid.UUID:
    async with db.session() as s:
        gen = models.Generation(
            universe_id=universe_id,
            exploration_id=exploration_id,
            media="image",
            operator="generate",
            backend_id="fake.image",
            model="fake",
            spec=spec(n),
            created_by=TEST_USER,
            status=status,
            estimated_usd=Decimal("0.08"),
            cost_usd=Decimal("0.08") if status == "completed" else Decimal("0"),
            error=error,
        )
        s.add(gen)
        await s.flush()
        if age:
            gen.created_at = datetime.now(UTC) - age
        return gen.id


async def test_jobs_lists_running_and_recent_generations_with_their_state(
    db: Database, migrated_url: str
) -> None:
    async with db.session() as s:
        moon = models.Universe(slug=f"jobs-{uuid.uuid4().hex[:6]}", name="Moon")
        other = models.Universe(slug=f"jobs-{uuid.uuid4().hex[:6]}", name="Other")
        s.add_all([moon, other])
        await s.flush()
        exploration = models.Exploration(universe_id=moon.id, kind="character", title="Arthur")
        s.add(exploration)
        await s.flush()
        moon_id, other_id, exploration_id = moon.id, other.id, exploration.id

    old_running = await make_generation(db, moon_id, "running", age=timedelta(days=3))
    await make_generation(db, moon_id, "completed", age=timedelta(days=3))  # too old
    failed = await make_generation(
        db,
        moon_id,
        "failed",
        error={"code": "provider_error", "message": "weird: -> 499", "retryable": False},
    )
    # Stored before the explanations existed (the creator's real test, ST-26): explained when
    # read, dated, and nothing to pay.
    old_failure = await make_generation(
        db,
        moon_id,
        "failed",
        age=timedelta(hours=23),
        error={
            "code": "provider_error",
            "message": "fal.muse-video-2: GET /requests/x -> 422: Value error, "
            "At least one reference image or audio clip is required",
            "retryable": False,
        },
    )
    done = await make_generation(db, moon_id, "completed", exploration_id=exploration_id, n=2)
    await make_generation(db, other_id, "running")  # another universe

    app = create_app(settings=make_settings(migrated_url), db=db)
    transport = httpx.ASGITransport(app=app)
    headers = {"authorization": f"Bearer {make_token()}"}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/api/v1/jobs", params={"universe_id": str(moon_id)}, headers=headers)
        assert r.status_code == 200, r.text
        jobs = r.json()
        by_id = {j["id"]: j for j in jobs}
        assert list(by_id) == [str(done), str(failed), str(old_failure), str(old_running)]
        assert by_id[str(done)]["status"] == "completed"
        assert by_id[str(done)]["label"] == "Image ×2 · Arthur"
        assert by_id[str(done)]["total"] == 2
        assert by_id[str(done)]["done"] == 0
        assert Decimal(by_id[str(done)]["settled_usd"]) == Decimal("0.08")
        assert by_id[str(failed)]["reason"].startswith("Le fournisseur a donné une réponse")
        old = by_id[str(old_failure)]
        assert old["reason"].startswith("Le modèle n’a reçu aucune image")
        assert "422" not in old["reason"] and old["settled_usd"] is None
        launched = datetime.fromisoformat(old["created_at"])
        assert timedelta(hours=22) < datetime.now(UTC) - launched < timedelta(hours=24)
        assert by_id[str(old_running)]["status"] == "running"
        assert by_id[str(old_running)]["settled_usd"] is None

        missing = await client.get(
            "/api/v1/jobs", params={"universe_id": str(uuid.uuid4())}, headers=headers
        )
        assert missing.status_code == 404
        anonymous = await client.get("/api/v1/jobs", params={"universe_id": str(moon_id)})
        assert anonymous.status_code == 401
