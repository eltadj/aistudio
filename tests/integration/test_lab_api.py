"""L1-03: explorations and generations through the API (docs/plan.md 16, revision 2).

The workflow itself runs in tests/workflows; here a recording launcher stands in for
Temporal, and the runner's steps are called directly when outputs are needed.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from services.api.main import create_app
from studio_core.assets import ObjectStore
from studio_core.config import load_assets_config, load_budget_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import OrchestratorUnavailable
from studio_core.lab.backends import BackendPool
from studio_core.lab.runner import GenerationRunner, LabDeps
from studio_core.media import MediaTools
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.fake import FakeImageBackend, FakeVideoBackend
from studio_core.providers.registry import load_capabilities
from tests.conftest import TEST_USER, make_settings, make_token

pytestmark = pytest.mark.integration
AUTH = {"Authorization": f"Bearer {make_token()}"}
CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
ASSETS = load_assets_config(CONFIG)


@dataclass
class RecordingLauncher:
    """Records the launches; `running=False` answers a cancel as if no workflow existed."""

    running: bool = True
    down: bool = False
    started: list[uuid.UUID] = field(default_factory=list)
    cancelled: list[uuid.UUID] = field(default_factory=list)

    async def start(self, generation_id: uuid.UUID) -> None:
        if self.down:
            raise OrchestratorUnavailable("cannot reach Temporal: connection refused")
        self.started.append(generation_id)

    async def cancel(self, generation_id: uuid.UUID) -> bool:
        self.cancelled.append(generation_id)
        return self.running


@dataclass
class Lab:
    api: httpx.AsyncClient
    app: FastAPI
    launcher: RecordingLauncher
    image: FakeImageBackend
    video: FakeVideoBackend

    def pool(self) -> BackendPool:
        pool: BackendPool = self.app.state.backends
        return pool


@pytest.fixture
async def lab(db: Database, migrated_url: str, object_store: ObjectStore) -> AsyncIterator[Lab]:
    launcher = RecordingLauncher()
    app = create_app(
        settings=make_settings(migrated_url), db=db, store=object_store, launcher=launcher
    )
    image = FakeImageBackend(CAPS.get("fake.image"), cost_usd_per_image=0.4)
    video = FakeVideoBackend(CAPS.get("fake.video"), cost_usd_per_s=0.05)
    app.state.backends = BackendPool(
        CAPS, include_fakes=True, adapters={"fake.image": image, "fake.video": video}
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
    ) as client:
        yield Lab(client, app, launcher, image, video)


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def image_spec(n: int = 3, **changes: Any) -> dict[str, Any]:
    return {
        "media": "image",
        "operator": "generate",
        "backend_id": "fake.image",
        "prompt": "Zoé, yellow raincoat",
        "params": {"size": "512x512"},
        "n_outputs": n,
        **changes,
    }


async def universe(api: httpx.AsyncClient) -> str:
    r = await api.post("/universes", json={"slug": f"moon-{uuid.uuid4().hex[:6]}", "name": "Moon"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def exploration(api: httpx.AsyncClient, uid: str, **body: Any) -> dict[str, Any]:
    r = await api.post(
        f"/universes/{uid}/explorations", json={"kind": "character", **body}, headers=key()
    )
    assert r.status_code == 201, r.text
    found: dict[str, Any] = r.json()
    return found


async def launch(
    api: httpx.AsyncClient, eid: str, spec: dict[str, Any], **body: Any
) -> httpx.Response:
    return await api.post(
        "/generations", json={"exploration_id": eid, "spec_draft": spec, **body}, headers=key()
    )


async def count_generations(db: Database) -> int:
    async with db.session() as s:
        return int(await s.scalar(select(func.count()).select_from(models.Generation)) or 0)


# ------------------------------------------------------------------ explorations
async def test_an_exploration_of_a_new_character_creates_its_draft(lab: Lab, db: Database) -> None:
    uid = await universe(lab.api)
    zoe = await exploration(lab.api, uid, title="Zoé", mode="director")
    assert (zoe["kind"], zoe["title"], zoe["mode"], zoe["status"]) == (
        "character",
        "Zoé",
        "director",
        "active",
    )
    assert (zoe["generations"], zoe["cost_usd"], zoe["cover_asset_id"]) == (0, 0.0, None)
    async with db.session() as s:
        entity = await s.get(models.Entity, uuid.UUID(zoe["entity_id"]))
        assert entity is not None
        assert (entity.name, entity.lifecycle, entity.created_by) == ("Zoé", "draft", TEST_USER)

    unnamed = await exploration(lab.api, uid)
    assert unnamed["title"] == "Nouveau personnage"  # the draft's default name
    voice = await exploration(lab.api, uid, kind="voice")
    assert (voice["title"], voice["entity_id"]) == ("Nouvelle voix", None)

    # An existing entity: no new draft, its name as title.
    again = await exploration(lab.api, uid, kind="outfit", entity_id=zoe["entity_id"])
    assert (again["entity_id"], again["title"]) == (zoe["entity_id"], "Zoé")
    async with db.session() as s:
        drafts = await s.scalar(select(func.count()).select_from(models.Entity))
    assert drafts == 2  # Zoé and the unnamed one

    bad = await lab.api.post(
        f"/universes/{uid}/explorations",
        json={"kind": "character", "brief": {"asset_ids": [str(uuid.uuid4())]}},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_input"
    unknown = await lab.api.post(f"/universes/{uuid.uuid4()}/explorations", json={"kind": "free"})
    assert unknown.status_code == 404


async def test_explorations_are_listed_patched_and_archived(lab: Lab) -> None:
    uid = await universe(lab.api)
    made = [await exploration(lab.api, uid, kind="free", title=f"E{i}") for i in range(3)]
    zoe = await exploration(lab.api, uid, title="Zoé")

    page = (await lab.api.get(f"/universes/{uid}/explorations", params={"limit": 2})).json()
    assert [e["title"] for e in page["items"]] == ["Zoé", "E2"]  # most recent first
    rest = (
        await lab.api.get(
            f"/universes/{uid}/explorations", params={"limit": 2, "cursor": page["next_cursor"]}
        )
    ).json()
    assert [e["title"] for e in rest["items"]] == ["E1", "E0"] and rest["next_cursor"] is None
    chars = (
        await lab.api.get(f"/universes/{uid}/explorations", params={"kind": "character"})
    ).json()
    assert [e["id"] for e in chars["items"]] == [zoe["id"]]

    sketch = {
        "asset_id": str(uuid.uuid4()),
        "sha256": "a" * 64,
        "media": "image",
        "role": "identity",
        "label": "Zoé, sketch",
        "reason": "imported",
    }
    r = await lab.api.patch(f"/explorations/{zoe['id']}", json={"pinned_refs": [sketch]})
    assert r.status_code == 422  # the asset does not exist

    r = await lab.api.patch(
        f"/explorations/{made[0]['id']}",
        json={"title": "  Laverie  de nuit ", "mode": "autopilot", "envelope": {"budget_usd": 2}},
    )
    assert r.status_code == 200, r.text
    patched = r.json()
    assert (patched["title"], patched["mode"]) == ("Laverie de nuit", "autopilot")
    assert patched["envelope"]["max_steps"] == 20
    assert patched["updated_at"] > made[0]["updated_at"]
    cleared = (
        await lab.api.patch(f"/explorations/{made[0]['id']}", json={"envelope": None})
    ).json()
    assert cleared["envelope"] is None and cleared["mode"] == "autopilot"

    archived = (
        await lab.api.patch(f"/explorations/{made[1]['id']}", json={"status": "archived"})
    ).json()
    assert archived["status"] == "archived"
    listed = (await lab.api.get(f"/universes/{uid}/explorations")).json()["items"]
    assert made[1]["id"] not in [e["id"] for e in listed]
    shelf = (
        await lab.api.get(f"/universes/{uid}/explorations", params={"status": "archived"})
    ).json()["items"]
    assert [e["id"] for e in shelf] == [made[1]["id"]]
    refused = await lab.api.patch(f"/explorations/{made[1]['id']}", json={"title": "x"})
    assert refused.status_code == 409 and refused.json()["code"] == "invalid_state_transition"
    back = await lab.api.patch(f"/explorations/{made[1]['id']}", json={"status": "active"})
    assert back.json()["status"] == "active"
    assert (await lab.api.get(f"/explorations/{made[1]['id']}")).json()["title"] == "E1"


# ------------------------------------------------------------------ estimate and launch
async def test_an_estimate_shows_the_cost_and_the_caps(lab: Lab, db: Database) -> None:
    r = await lab.api.post("/generations/estimate", json={"spec_draft": image_spec(3)})
    assert r.status_code == 200, r.text
    estimate = r.json()
    assert (estimate["estimated_usd"], estimate["units"], estimate["unit"]) == (1.2, 3, "images")
    assert estimate["requires_confirmation"] is True and estimate["confirm_above_usd"] == 1
    assert [c["scope"] for c in estimate["caps"]] == ["lab", "daily"]
    assert estimate["caps"][0]["remaining_usd"] == 30 and estimate["blocking"] is None
    cheap = (await lab.api.post("/generations/estimate", json={"spec_draft": image_spec(2)})).json()
    assert cheap["requires_confirmation"] is False
    assert await count_generations(db) == 0  # nothing written

    bad = await lab.api.post(
        "/generations/estimate", json={"spec_draft": image_spec(1, params={"size": "100x100"})}
    )
    assert bad.status_code == 422 and bad.json()["field"] == "spec_draft"
    refused = await lab.api.post(
        "/generations/estimate", json={"spec_draft": image_spec(1, backend_id="meta.muse-image-2")}
    )
    assert refused.status_code == 422  # no key configured here


async def test_a_launch_must_confirm_an_estimate_above_the_threshold(
    lab: Lab, db: Database
) -> None:
    uid = await universe(lab.api)
    zoe = await exploration(lab.api, uid, title="Zoé")

    r = await lab.api.post(
        "/generations", json={"exploration_id": zoe["id"], "spec_draft": image_spec(3)}
    )
    assert r.status_code == 422 and r.json()["field"] == "Idempotency-Key"

    r = await launch(lab.api, zoe["id"], image_spec(3))
    assert r.status_code == 409 and r.json()["code"] == "confirmation_required"
    assert r.json()["estimated_usd"] == "1.2"
    r = await launch(lab.api, zoe["id"], image_spec(3), confirm_usd=1.0)
    assert r.status_code == 409 and r.json()["code"] == "confirmation_required"
    assert await count_generations(db) == 0 and lab.launcher.started == []

    headers = key()
    body = {
        "exploration_id": zoe["id"],
        "spec_draft": image_spec(3),
        "confirm_usd": 1.2,
        "prompt_doc": {"segments": [{"kind": "text", "text": "Zoé, yellow raincoat"}]},
    }
    r = await lab.api.post("/generations", json=body, headers=headers)
    assert r.status_code == 202, r.text
    gen = r.json()
    assert (gen["status"], gen["estimated_usd"], gen["cost_usd"], gen["n_outputs"]) == (
        "queued",
        1.2,
        0.0,
        3,
    )
    assert (gen["exploration_id"], gen["mode"], gen["created_by"]) == (
        zoe["id"],
        "copilot",
        TEST_USER,
    )
    assert gen["prompt_doc"]["segments"][0]["text"] == "Zoé, yellow raincoat"
    assert lab.launcher.started == [uuid.UUID(gen["id"])]

    again = await lab.api.post("/generations", json=body, headers=headers)
    assert again.status_code == 202 and again.json()["id"] == gen["id"]
    assert again.headers["Idempotency-Replayed"] == "true"
    assert lab.launcher.started == [uuid.UUID(gen["id"])]  # started once

    detail = (await lab.api.get(f"/generations/{gen['id']}")).json()
    assert detail["spec"]["n_outputs"] == 3 and detail["request_hash"] is None  # not prepared
    listed = (await lab.api.get(f"/explorations/{zoe['id']}")).json()
    assert listed["generations"] == 1


async def test_a_launch_over_a_cap_is_refused_at_once(lab: Lab, db: Database) -> None:
    uid = await universe(lab.api)
    zoe = await exploration(lab.api, uid)
    guard = BudgetGuard(db, load_budget_config(CONFIG))
    await guard.reserve(provider="fake.video", usd=29.5, units=1, unit="seconds", scope="lab")
    r = await launch(lab.api, zoe["id"], image_spec(3), confirm_usd=5)
    assert r.status_code == 409 and r.json()["code"] == "budget_exceeded"
    assert r.json()["scope"] == "lab"
    estimate = (
        await lab.api.post("/generations/estimate", json={"spec_draft": image_spec(3)})
    ).json()
    assert estimate["blocking"] == "lab"
    assert await count_generations(db) == 0


async def test_an_orchestrator_down_fails_the_generation_and_frees_the_key(
    lab: Lab, db: Database
) -> None:
    uid = await universe(lab.api)
    zoe = await exploration(lab.api, uid)
    lab.launcher.down = True
    headers = key()
    body = {"exploration_id": zoe["id"], "spec_draft": image_spec(2)}
    r = await lab.api.post("/generations", json=body, headers=headers)
    assert r.status_code == 503 and r.json()["code"] == "orchestrator_unavailable"
    async with db.session() as s:
        [failed] = list(await s.scalars(select(models.Generation)))
        assert failed.status == "failed" and failed.finished_at is not None
        assert failed.error is not None and failed.error["code"] == "orchestrator_unavailable"

    lab.launcher.down = False
    retry = await lab.api.post("/generations", json=body, headers=headers)
    assert retry.status_code == 202 and retry.json()["id"] != str(failed.id)
    assert "Idempotency-Replayed" not in retry.headers


# ------------------------------------------------------------------ cancel
async def test_a_cancel_before_submission_ends_the_generation(lab: Lab, db: Database) -> None:
    uid = await universe(lab.api)
    zoe = await exploration(lab.api, uid)
    gen = (await launch(lab.api, zoe["id"], image_spec(1))).json()

    r = await lab.api.post(f"/generations/{gen['id']}/cancel")
    assert r.status_code == 202 and r.json()["status"] == "queued"  # the workflow ends it
    assert lab.launcher.cancelled == [uuid.UUID(gen["id"])]

    lab.launcher.running = False  # no workflow: the API ends it itself
    r = await lab.api.post(f"/generations/{gen['id']}/cancel")
    assert r.status_code == 202 and r.json()["status"] == "cancelled"
    assert r.json()["finished_at"] is not None
    again = await lab.api.post(f"/generations/{gen['id']}/cancel")
    assert again.status_code == 202 and again.json()["status"] == "cancelled"

    submitted = (await launch(lab.api, zoe["id"], image_spec(1))).json()
    async with db.session() as s:
        row = await s.get(models.Generation, uuid.UUID(submitted["id"]))
        assert row is not None
        row.status = "submitted"
    r = await lab.api.post(f"/generations/{submitted['id']}/cancel")
    assert r.status_code == 409 and r.json()["code"] == "invalid_state_transition"
    assert (await lab.api.post(f"/generations/{uuid.uuid4()}/cancel")).status_code == 404


# ------------------------------------------------------------------ feed and outputs
async def run(lab: Lab, db: Database, store: ObjectStore, generation_id: str) -> None:
    """What the workflow does for an image, step by step (tests/workflows runs it whole)."""
    deps = LabDeps(
        db=db,
        store=store,
        assets_config=ASSETS,
        guard=BudgetGuard(db, load_budget_config(CONFIG)),
        backends=lab.pool(),
        presign_ttl_s=600,
        media=MediaTools(ASSETS.media),
    )
    runner = GenerationRunner(deps)
    gid = uuid.UUID(generation_id)
    await runner.prepare(gid)
    await runner.run(gid)
    await runner.settle(gid)


async def test_the_gallery_feed_and_output_actions(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    zoe = await exploration(lab.api, uid, title="Zoé")
    other = await exploration(lab.api, uid, kind="free")
    first = (await launch(lab.api, zoe["id"], image_spec(2))).json()
    second = (await launch(lab.api, zoe["id"], image_spec(2, prompt="Zoé, back view"))).json()
    third = (await launch(lab.api, other["id"], image_spec(1))).json()
    for gen in (first, second, third):
        await run(lab, db, object_store, gen["id"])

    feed = (await lab.api.get("/generations", params={"universe_id": uid})).json()
    assert [g["id"] for g in feed["items"]] == [third["id"], second["id"], first["id"]]
    top = feed["items"][1]
    assert (top["status"], top["cost_usd"], len(top["outputs"])) == ("completed", 0.8, 2)
    shown = top["outputs"][0]["asset"]
    assert (shown["kind"], shown["width"], shown["height"]) == ("image", 512, 512)
    assert shown["thumbnail_asset_id"] is not None

    page = (await lab.api.get("/generations", params={"universe_id": uid, "limit": 2})).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = (
        await lab.api.get(
            "/generations", params={"universe_id": uid, "limit": 2, "cursor": page["next_cursor"]}
        )
    ).json()
    assert [g["id"] for g in rest["items"]] == [first["id"]]
    mine = (await lab.api.get("/generations", params={"exploration_id": zoe["id"]})).json()
    assert {g["id"] for g in mine["items"]} == {first["id"], second["id"]}
    by_entity = (
        await lab.api.get(
            "/generations", params={"universe_id": uid, "entity_id": zoe["entity_id"]}
        )
    ).json()
    assert len(by_entity["items"]) == 2
    assert (await lab.api.get("/generations")).status_code == 422  # universe or exploration

    keep, reject = (o["id"] for o in top["outputs"])
    r = await lab.api.patch(
        f"/generation-outputs/{keep}",
        json={
            "state": "kept",
            "rating": 5,
            "tags": ["Pluie", "pluie", " face "],
            "note": "la bonne",
        },
    )
    assert r.status_code == 200, r.text
    assert (r.json()["state"], r.json()["rating"], r.json()["tags"]) == (
        "kept",
        5,
        ["Pluie", "face"],  # kept as typed, deduplicated whatever the case
    )
    cleared = (await lab.api.patch(f"/generation-outputs/{keep}", json={"rating": None})).json()
    assert cleared["rating"] is None and cleared["note"] == "la bonne"
    assert (
        await lab.api.patch(f"/generation-outputs/{keep}", json={"rating": 6})
    ).status_code == 422
    await lab.api.patch(f"/generation-outputs/{reject}", json={"state": "rejected"})

    second_now = (await lab.api.get("/generations", params={"exploration_id": zoe["id"]})).json()
    outputs = next(g for g in second_now["items"] if g["id"] == second["id"])["outputs"]
    assert [o["id"] for o in outputs] == [keep]  # rejected outputs are hidden by default
    rejected = (
        await lab.api.get("/generations", params={"universe_id": uid, "state": "rejected"})
    ).json()
    assert [g["id"] for g in rejected["items"]] == [second["id"]]
    detail = (await lab.api.get(f"/generations/{second['id']}")).json()
    assert len(detail["outputs"]) == 2  # the inspector shows everything
    assert detail["request_hash"] and detail["request"]["n"] == 2

    cover = (await lab.api.get(f"/explorations/{zoe['id']}")).json()
    kept_asset = next(o for o in detail["outputs"] if o["id"] == keep)["asset"]["id"]
    assert (cover["generations"], cover["cost_usd"], cover["cover_asset_id"]) == (
        2,
        1.6,
        kept_asset,
    )

    # A variation of a kept output: same source asset, lineage recorded.
    variation = await launch(
        lab.api,
        zoe["id"],
        image_spec(1, operator="variation", source_asset_id=kept_asset, prompt=""),
        source_output_id=keep,
    )
    assert variation.status_code == 202, variation.text
    assert variation.json()["parent_generation_id"] == second["id"]
    lineage = (await lab.api.get(f"/generations/{second['id']}")).json()
    assert lineage["children"] == [variation.json()["id"]]
