"""M0-05: /health reports database, storage and Temporal."""

from __future__ import annotations

import httpx
import pytest

from services.api.main import create_app
from studio_core import health
from studio_core.db.session import Database
from tests.conftest import make_settings

pytestmark = pytest.mark.integration


async def _get(app) -> httpx.Response:  # type: ignore[no-untyped-def]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get("/api/v1/health")


async def test_health_reports_each_dependency(db: Database, migrated_url: str) -> None:
    # Real database; storage and Temporal point at a closed port.
    app = create_app(settings=make_settings(migrated_url, anthropic_api_key="sk-test"), db=db)
    r = await _get(app)
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert set(body["checks"]) == {"database", "storage", "temporal"}
    assert body["checks"]["database"]["ok"] is True
    assert body["checks"]["storage"]["ok"] is False
    assert body["checks"]["temporal"]["ok"] is False
    assert body["providers"] == ["anthropic"]
    assert "sk-test" not in r.text


async def test_health_ok_when_all_checks_pass(
    db: Database, migrated_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def ok(name: str) -> health.ServiceCheck:
        return health.ServiceCheck(name=name, ok=True, detail="fine", latency_ms=1)

    monkeypatch.setattr(health, "check_storage", lambda *a, **k: ok("storage"))
    monkeypatch.setattr(health, "check_temporal", lambda *a, **k: ok("temporal"))
    r = await _get(create_app(settings=make_settings(migrated_url), db=db))
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_version_gives_the_deployed_release_without_a_token(
    db: Database, migrated_url: str
) -> None:
    """ST-04: the deploy workflow waits for the new release, the console compares its own."""
    app = create_app(settings=make_settings(migrated_url, studio_release="abc1234"), db=db)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/api/v1/version")
    assert r.status_code == 200
    assert r.json()["release"] == "abc1234"
    bare = create_app(settings=make_settings(migrated_url), db=db)
    transport = httpx.ASGITransport(app=bare)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/api/v1/version")).json()["release"] is None
