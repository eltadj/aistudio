"""L1-07: a character sheet from the API to Temporal (docs/plan.md 12 and 17.7 step 7).

A concept is chosen; the sheet makes one generation per set from it, run one after the
other by CharacterSheetWorkflow; each output arrives with the metadata of its cell (a view
with its angle). A paused sheet starts no new set; a cancelled one ends the sets not started.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from temporalio.client import Client

from services.api.main import create_app
from services.worker.main import build_worker
from studio_core.assets import ObjectStore
from studio_core.config import load_budget_config
from studio_core.db.session import Database
from studio_core.lab.backends import BackendPool
from studio_core.lab.launcher import TemporalLauncher
from studio_core.lab.runner import LabDeps
from studio_core.media import MediaTools
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.fake import FakeImageBackend
from tests.conftest import make_settings, make_token
from tests.workflows.test_lab_api_temporal import ASSETS, CAPS, CONFIG, FAST, finished

pytestmark = pytest.mark.integration
VIEW_YAWS = [0, -45, 45, -90, 90, 180]


def pool(latency_s: float = 0.0) -> BackendPool:
    image = FakeImageBackend(CAPS.get("fake.image"), cost_usd_per_image=0.04, latency_s=latency_s)
    return BackendPool(CAPS, include_fakes=True, adapters={"fake.image": image})


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


@asynccontextmanager
async def studio(
    db: Database, store: ObjectStore, client: Client, url: str, *, latency_s: float = 0.0
) -> AsyncIterator[httpx.AsyncClient]:
    queue = f"test-sheet-{uuid.uuid4().hex[:8]}"

    async def connect() -> Client:
        return client

    app = create_app(
        settings=make_settings(url),
        db=db,
        store=store,
        launcher=TemporalLauncher(connect, task_queue=queue, config=FAST),
    )
    app.state.backends = pool()
    deps = LabDeps(
        db=db,
        store=store,
        assets_config=ASSETS,
        guard=BudgetGuard(db, load_budget_config(CONFIG)),
        backends=pool(latency_s),
        presign_ttl_s=600,
        media=MediaTools(ASSETS.media),
    )
    headers = {"Authorization": f"Bearer {make_token()}"}
    async with (
        build_worker(client, queue, deps),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=headers
        ) as api,
    ):
        yield api


async def with_concept(api: httpx.AsyncClient) -> dict[str, Any]:
    """A character exploration whose concept is chosen (steps 1 to 6)."""
    u = (
        await api.post("/universes", json={"slug": f"m-{uuid.uuid4().hex[:6]}", "name": "M"})
    ).json()
    arthur = (
        await api.post(
            f"/universes/{u['id']}/explorations",
            json={"kind": "character", "title": "Arthur"},
            headers=key(),
        )
    ).json()
    spec = {
        "media": "image",
        "operator": "generate",
        "backend_id": "fake.image",
        "prompt": "an old night watchman, mustard sweater",
        "params": {"size": "832x1216"},
        "n_outputs": 2,
    }
    r = await api.post(
        "/generations", json={"exploration_id": arthur["id"], "spec_draft": spec}, headers=key()
    )
    assert r.status_code == 202, r.text
    concepts = await finished(api, r.json()["id"])
    r = await api.post(
        f"/explorations/{arthur['id']}/concept",
        json={"output_id": concepts["outputs"][1]["id"]},
        headers=key(),
    )
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()["exploration"]
    return found


async def test_a_sheet_makes_views_with_their_angle_and_expressions(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    async with studio(db, object_store, temporal_client, migrated_url) as api:
        arthur = await with_concept(api)
        # Before a concept, no sheet: checked on another exploration.
        r = await api.post(
            f"/explorations/{arthur['id']}/character-sheet/estimate",
            json={"backend_id": "fake.image"},
        )
        assert r.status_code == 200, r.text
        estimate = r.json()
        assert estimate["concept_asset_id"] == arthur["concept_asset_id"]
        assert [(s["set"], len(s["cells"])) for s in estimate["available"]] == [
            ("views", 6),
            ("expressions", 6),
            ("poses", 5),
        ]
        assert [s["free"] for s in estimate["available"]] == [None, "expression", "pose"]
        assert [s["estimated_usd"] for s in estimate["sets"]] == [0.24, 0.24, 0.2]
        assert estimate["estimated_usd"] == 0.68 and not estimate["requires_confirmation"]

        sets = [{"set": "views"}, {"set": "expressions", "extra": ["malicieux"]}]
        r = await api.post(
            f"/explorations/{arthur['id']}/character-sheet",
            json={"backend_id": "fake.image", "sets": sets},
            headers=key(),
        )
        assert r.status_code == 202, r.text
        sheet = r.json()
        views_id, expressions_id = (g["id"] for g in sheet["generations"])
        views = await finished(api, views_id)
        expressions = await finished(api, expressions_id)
        assert (views["status"], expressions["status"]) == ("completed", "completed")

        # Six views, each with the angle of its cell, from the concept as identity reference.
        assert views["sheet"]["sheet_id"] == sheet["sheet_id"]
        assert [c["label"] for c in views["sheet"]["cells"]][:2] == ["face", "trois-quarts gauche"]
        assert [o["attrs"]["view_yaw"] for o in views["outputs"]] == VIEW_YAWS
        assert views["outputs"][1]["attrs"]["preset"] == "views.three_quarter_left"
        assert {o["attrs"]["framing"] for o in views["outputs"]} == {"wide"}
        [ref] = views["spec"]["references"]
        assert ref["item"]["asset_id"] == arthur["concept_asset_id"]
        assert (ref["item"]["role"], ref["scope"]) == ("identity", "candidate")
        prompt = views["request"]["prompt"]
        assert prompt.startswith("an old night watchman, mustard sweater Arthur as in @Image1.")
        assert "1. front view; 2. three-quarter left view;" in prompt
        assert views["request"]["n"] == 6

        # Seven expressions: the six of the preset and the one added.
        labels = [c["label"] for c in expressions["sheet"]["cells"]]
        assert labels[-1] == "malicieux" and len(expressions["outputs"]) == 7
        assert [o["attrs"]["expression"] for o in expressions["outputs"]][-2:] == [
            "fear",
            "malicieux",
        ]
        feed = (await api.get("/generations", params={"exploration_id": arthur["id"]})).json()
        assert sum(1 for g in feed["items"] if g["sheet"]) == 2


async def test_a_sheet_is_paused_then_cancelled(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    async with studio(db, object_store, temporal_client, migrated_url, latency_s=1.0) as api:
        arthur = await with_concept(api)
        sets = [{"set": "views"}, {"set": "expressions"}, {"set": "poses"}]
        r = await api.post(
            f"/explorations/{arthur['id']}/character-sheet",
            json={"backend_id": "fake.image", "sets": sets},
            headers=key(),
        )
        assert r.status_code == 202, r.text
        sheet_id = r.json()["sheet_id"]
        first, second, third = (g["id"] for g in r.json()["generations"])
        paused = await api.post(f"/character-sheets/{sheet_id}/pause")
        assert paused.status_code == 202 and paused.json()["running"] is True

        assert (await finished(api, first))["status"] == "completed"  # the running set ends
        await asyncio.sleep(1.0)
        waiting = (await api.get(f"/generations/{second}")).json()
        assert waiting["status"] == "queued"  # no new set while paused

        assert (await api.post(f"/character-sheets/{sheet_id}/cancel")).status_code == 202
        for gid in (second, third):
            gen = await finished(api, gid)
            assert (gen["status"], gen["cost_usd"], gen["outputs"]) == ("cancelled", 0, [])
        budget = (await api.get("/budget")).json()
        assert budget["lab"]["reserved_usd"] == 0

        # Once finished, a signal says so; an unknown sheet is not found.
        late = await api.post(f"/character-sheets/{sheet_id}/resume")
        assert late.status_code == 202
        for _ in range(50):
            if not late.json()["running"]:
                break
            await asyncio.sleep(0.1)
            late = await api.post(f"/character-sheets/{sheet_id}/resume")
        assert late.json()["running"] is False
        assert (await api.post(f"/character-sheets/{uuid.uuid4()}/pause")).status_code == 404
