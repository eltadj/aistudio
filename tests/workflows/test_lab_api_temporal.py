"""L1-03 end to end: POST /generations starts LabGenerationWorkflow on Temporal, a worker
runs it, and the gallery feed shows the outputs (docs/plan.md 12 and 16)."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from temporalio.client import Client

from services.api.main import create_app
from services.worker.main import build_worker
from studio_core.assets import ObjectStore
from studio_core.config import (
    LabGenerationConfig,
    RetryConfig,
    WorkflowsConfig,
    load_assets_config,
    load_budget_config,
)
from studio_core.db.session import Database
from studio_core.lab.backends import BackendPool
from studio_core.lab.launcher import TemporalLauncher
from studio_core.lab.runner import LabDeps
from studio_core.media import MediaTools
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.fake import FakeImageBackend
from studio_core.providers.registry import load_capabilities
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.integration

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
ASSETS = load_assets_config(CONFIG)
FAST = WorkflowsConfig(
    retry=RetryConfig(initial_interval_s=0.05, backoff=1.0, max_interval_s=0.1, max_attempts=3),
    lab_generation=LabGenerationConfig(
        step_timeout_s=30, submit_timeout_s=30, collect_timeout_s=120
    ),
)


def pool() -> BackendPool:
    """Same prices on both sides: the API estimates, the worker reserves the same amount."""
    image = FakeImageBackend(CAPS.get("fake.image"), cost_usd_per_image=0.04)
    return BackendPool(CAPS, include_fakes=True, adapters={"fake.image": image})


async def finished(api: httpx.AsyncClient, generation_id: str) -> dict[str, Any]:
    for _ in range(200):
        gen: dict[str, Any] = (await api.get(f"/generations/{generation_id}")).json()
        if gen["status"] in ("completed", "failed", "cancelled", "budget_blocked"):
            return gen
        await asyncio.sleep(0.05)
    raise AssertionError(f"generation {generation_id} did not finish")


async def test_a_launch_from_the_api_runs_on_temporal(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    queue = f"test-api-{uuid.uuid4().hex[:8]}"

    async def connect() -> Client:
        return temporal_client

    app = create_app(
        settings=make_settings(migrated_url),
        db=db,
        store=object_store,
        launcher=TemporalLauncher(connect, task_queue=queue, config=FAST),
    )
    app.state.backends = pool()
    media = MediaTools(ASSETS.media)
    deps = LabDeps(
        db=db,
        store=object_store,
        assets_config=ASSETS,
        guard=BudgetGuard(db, load_budget_config(CONFIG)),
        backends=pool(),
        presign_ttl_s=600,
        media=media,
    )
    headers = {"Authorization": f"Bearer {make_token()}"}
    async with (
        build_worker(temporal_client, queue, deps),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=headers
        ) as api,
    ):
        u = (await api.post("/universes", json={"slug": "moon", "name": "Moon"})).json()
        zoe = (
            await api.post(
                f"/universes/{u['id']}/explorations", json={"kind": "character", "title": "Zoé"}
            )
        ).json()
        spec = {
            "media": "image",
            "operator": "generate",
            "backend_id": "fake.image",
            "prompt": "Zoé, yellow raincoat",
            "params": {"size": "512x512"},
            "n_outputs": 4,
        }
        r = await api.post(
            "/generations",
            json={"exploration_id": zoe["id"], "spec_draft": spec},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
        assert r.status_code == 202, r.text
        gen = await finished(api, r.json()["id"])
        assert (gen["status"], gen["cost_usd"], gen["attempts"]) == ("completed", 0.16, 1)
        assert gen["request_hash"] and len(gen["outputs"]) == 4
        assert len({o["asset"]["sha256"] for o in gen["outputs"]}) == 4

        feed = (await api.get("/generations", params={"exploration_id": zoe["id"]})).json()
        assert [len(g["outputs"]) for g in feed["items"]] == [4]
        budget = (await api.get("/budget")).json()
        assert budget["lab"]["spent_usd"] == 0.16 and budget["lab"]["reserved_usd"] == 0

        # Cancelling a finished generation is refused; its workflow is gone.
        r = await api.post(f"/generations/{gen['id']}/cancel")
        assert r.status_code == 409
