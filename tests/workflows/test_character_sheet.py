"""L1-07: a character sheet from the API to Temporal (docs/plan.md 12 and 17.7 step 7).

A concept is chosen; the sheet makes one generation of one image per cell from it (ADR 0008),
run one after the other by CharacterSheetWorkflow; each image arrives with the metadata of its
cell (a view with its angle). A paused sheet starts no new cell; a cancelled one ends the cells
not started.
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
from studio_core.providers.fake import FakeImageBackend, FakeVideoBackend
from tests.conftest import make_settings, make_token
from tests.workflows.test_lab_api_temporal import ASSETS, CAPS, CONFIG, FAST, finished

pytestmark = pytest.mark.integration
VIEW_YAWS = [0, -45, 45, -90, 90, 180]


def pool(latency_s: float = 0.0) -> BackendPool:
    image = FakeImageBackend(CAPS.get("fake.image"), cost_usd_per_image=0.04, latency_s=latency_s)
    video = FakeVideoBackend(CAPS.get("fake.video"), cost_usd_per_s=0.05, latency_s=latency_s)
    return BackendPool(
        CAPS, include_fakes=True, adapters={"fake.image": image, "fake.video": video}
    )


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
            ("in_set", 3),
            ("motions", 2),
        ]
        free = [None, "expression", "pose", "setting", "motion"]
        assert [s["free"] for s in estimate["available"]] == free
        assert [s["media"] for s in estimate["available"]] == ["image"] * 4 + ["video"]
        assert [s["estimated_usd"] for s in estimate["sets"]] == [0.24, 0.24, 0.2, 0.12, 0.4]
        assert estimate["estimated_usd"] == 1.2

        sets = [{"set": "views"}, {"set": "expressions", "extra": ["malicieux"]}]
        r = await api.post(
            f"/explorations/{arthur['id']}/character-sheet",
            json={"backend_id": "fake.image", "sets": sets},
            headers=key(),
        )
        assert r.status_code == 202, r.text
        sheet = r.json()
        made = [await finished(api, g["id"]) for g in sheet["generations"]]
        assert {g["status"] for g in made} == {"completed"}
        views = [g for g in made if g["sheet"]["set"] == "views"]
        expressions = [g for g in made if g["sheet"]["set"] == "expressions"]
        assert (len(views), len(expressions)) == (6, 7)

        # Six views, one image each with the angle of its cell, from the concept as identity.
        assert {g["sheet"]["sheet_id"] for g in made} == {sheet["sheet_id"]}
        # The concept is kept with the sheet: another one chosen later makes it dated (ST-21).
        assert {g["sheet"]["concept_asset_id"] for g in made} == {arthur["concept_asset_id"]}
        assert [g["sheet"]["cells"][0]["label"] for g in views][:2] == [
            "face",
            "trois-quarts gauche",
        ]
        outputs = [o for g in views for o in g["outputs"]]
        assert [o["attrs"]["view_yaw"] for o in outputs] == VIEW_YAWS
        assert outputs[1]["attrs"]["preset"] == "views.three_quarter_left"
        assert {o["attrs"]["framing"] for o in outputs} == {"wide"}
        assert len({o["asset"]["sha256"] for o in outputs}) == 6  # six different pictures
        assert all(o["composition"]["suspect"] is None for o in outputs)
        for g in views:
            [ref] = g["spec"]["references"]
            assert ref["item"]["asset_id"] == arthur["concept_asset_id"]
            assert (ref["item"]["role"], ref["scope"]) == ("identity", "candidate")
            assert g["request"]["n"] == 1
        prompt = views[1]["request"]["prompt"]
        assert prompt.startswith("an old night watchman, mustard sweater Arthur as in @Image1.")
        assert "three-quarter left view" in prompt and "front view" not in prompt

        # Seven expressions: the six of the preset and the one added.
        assert expressions[-1]["sheet"]["cells"][0]["label"] == "malicieux"
        assert [g["outputs"][0]["attrs"]["expression"] for g in expressions][-2:] == [
            "fear",
            "malicieux",
        ]
        feed = (await api.get("/generations", params={"exploration_id": arthur["id"]})).json()
        assert sum(1 for g in feed["items"] if g["sheet"]) == 13


async def test_a_set_of_clips_gives_motion_references(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    """L2-08: walk and turn as short videos from the concept and the approved views; a person
    approves one in its cell and it becomes a `motion` reference, never an identity image."""
    async with studio(db, object_store, temporal_client, migrated_url) as api:
        arthur = await with_concept(api)
        base = f"/explorations/{arthur['id']}/character-sheet"
        r = await api.post(
            base,
            json={
                "backend_id": "fake.image",
                "sets": [{"set": "views", "only": ["front", "back"]}],
            },
            headers=key(),
        )
        views = [await finished(api, g["id"]) for g in r.json()["generations"]]
        for cell, view in zip(("front", "back"), views, strict=True):
            r = await api.post(
                f"{base}/cells/views/{cell}/approve",
                json={"output_id": view["outputs"][0]["id"], "confirm": True},
            )
            assert r.status_code == 200, r.text

        sets = [{"set": "motions", "extra": ["salue de la main"]}]
        r = await api.post(f"{base}/estimate", json={"backend_id": "fake.image", "sets": sets})
        assert r.json()["estimated_usd"] == 0.6, r.text  # three clips of 4 s at 0.05 $/s
        r = await api.post(
            base, json={"backend_id": "fake.image", "sets": sets, "confirm_usd": 1}, headers=key()
        )
        assert r.status_code == 202, r.text
        clips = [await finished(api, g["id"]) for g in r.json()["generations"]]
        assert [(g["media"], g["backend_id"], g["status"]) for g in clips] == [
            ("video", "fake.video", "completed")
        ] * 3
        assert [g["sheet"]["cells"][0]["label"] for g in clips] == [
            "marche",
            "demi-tour",
            "salue de la main",
        ]
        # The concept first, then the approved views; the text names them.
        images = [ref["item"]["asset_id"] for ref in clips[1]["spec"]["references"]]
        assert images == [
            arthur["concept_asset_id"],
            *(v["outputs"][0]["asset"]["id"] for v in views),
        ]
        prompt = clips[1]["spec"]["prompt"]
        assert "Arthur as in @Image1, @Image2, @Image3." in prompt
        assert "turns all the way around" in prompt and "no cut" in prompt
        turn = clips[1]["outputs"][0]
        assert turn["asset"]["kind"] == "video" and turn["asset"]["duration_ms"] >= 4000 - 42
        assert (turn["asset"]["width"], turn["asset"]["height"]) == (720, 1280)

        # A clip takes no image cell, an image no clip cell.
        for set_key, cell, output in (
            ("views", "front", turn),
            ("motions", "turn", views[0]["outputs"][0]),
        ):
            r = await api.put(
                f"{base}/cells/{set_key}/{cell}", json={"output_id": output["id"], "confirm": True}
            )
            assert r.status_code == 422, r.text
        r = await api.post(
            f"{base}/cells/motions/turn/approve", json={"output_id": turn["id"], "confirm": False}
        )
        assert r.status_code == 200, r.text
        item = r.json()["item"]
        assert (item["role"], item["status"], item["asset"]["kind"]) == (
            "motion",
            "approved",
            "video",
        )
        assert item["tags"] == ["demi-tour"] and item["attrs"]["pose"] == "turn"


async def test_a_sheet_is_paused_then_cancelled(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    async with studio(db, object_store, temporal_client, migrated_url, latency_s=1.0) as api:
        arthur = await with_concept(api)
        sets = [
            {"set": "views", "only": ["front", "back"]},
            {"set": "expressions", "only": ["joy"]},
        ]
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

        assert (await finished(api, first))["status"] == "completed"  # the running cell ends
        await asyncio.sleep(1.0)
        waiting = (await api.get(f"/generations/{second}")).json()
        assert waiting["status"] == "queued"  # no new cell while paused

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
