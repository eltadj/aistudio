"""L2-09: the Autopilot from the API to Temporal (docs/plan.md 12, 17.7 and 17.10).

From a description to a sheet inside an envelope, with fakes: it stops where a person decides
(the references, the canon), at 80 % of its envelope and on what it doubts; it is paused, given
an instruction and taken back while it runs.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from temporalio.client import Client

from services.api.main import create_app
from services.worker.main import build_worker, studio_deps
from studio_core.assets import ObjectStore
from studio_core.assets.embeddings import FingerprintEmbedder
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.lab.backends import BackendPool
from studio_core.lab.launcher import TemporalLauncher
from studio_core.providers.fake import (
    FakeAudioBackend,
    FakeImageBackend,
    FakeLLM,
    FakeVideoBackend,
)
from studio_core.providers.llm import LLMCall
from tests.conftest import make_settings, make_token
from tests.workflows.test_lab_api_temporal import CAPS, FAST

pytestmark = pytest.mark.integration

PROFILE = {
    "name": "Arthur Penn",
    "names": ["Arthur"],
    "logline": "Veilleur de nuit qui parle aux machines",
    "core": [{"key": "silhouette", "value": "voûté"}],
    "surface": [{"key": "outfit", "value": "pull moutarde"}],
    "palette": ["#C9A227"],
    "personality": "Doux et patient",
    "voice_brief": "Old, warm, slightly hoarse male voice",
    "donts": ["jamais de lunettes"],
    "tags": ["nuit"],
    "generation_prompt": "An old night watchman of a laundromat, mustard sweater",
}


def claude() -> FakeLLM:
    """The profile of any description; the concepts ranked from the last to the first."""

    def ranking(call: LLMCall) -> dict[str, Any]:
        return {
            "ranking": [
                {"index": n, "reason": f"Image {n} : fidèle"}
                for n in range(len(call.images), 0, -1)
            ]
        }

    return (
        FakeLLM(usd_per_1k_tokens=0.001)
        .on(purpose="assist.structure_profile", respond=PROFILE)
        .on(purpose="assist.rank_concepts", respond=ranking)
    )


def pool(latency_s: float = 0.0) -> BackendPool:
    return BackendPool(
        CAPS,
        include_fakes=True,
        adapters={
            "fake.image": FakeImageBackend(
                CAPS.get("fake.image"), cost_usd_per_image=0.04, latency_s=latency_s
            ),
            "fake.video": FakeVideoBackend(CAPS.get("fake.video"), cost_usd_per_s=0.05),
            "fake.audio": FakeAudioBackend(CAPS.get("fake.audio"), cost_usd_per_1k_chars=0.1),
        },
    )


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


@asynccontextmanager
async def studio(
    db: Database,
    store: ObjectStore,
    client: Client,
    url: str,
    *,
    latency_s: float = 0.0,
    llm: FakeLLM | None = None,
) -> AsyncIterator[httpx.AsyncClient]:
    queue = f"test-autopilot-{uuid.uuid4().hex[:8]}"
    settings = make_settings(url)
    llm = llm or claude()

    async def connect() -> Client:
        return client

    app = create_app(
        settings=settings,
        db=db,
        store=store,
        launcher=TemporalLauncher(connect, task_queue=queue, config=FAST),
        assist_llm=llm,
    )
    app.state.backends = pool()
    deps = studio_deps(
        settings, db, store, llm=llm, embedder=FingerprintEmbedder(usd_per_image=0.001)
    )
    deps.backends = pool(latency_s)
    async with (
        build_worker(client, queue, deps),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test/api/v1",
            headers={"Authorization": f"Bearer {make_token()}"},
        ) as api,
    ):
        yield api


async def described(api: httpx.AsyncClient, kind: str = "character") -> dict[str, Any]:
    """An exploration with a description, as the first step of a journey leaves it."""
    slug = f"m-{uuid.uuid4().hex[:6]}"
    u = (await api.post("/universes", json={"slug": slug, "name": "M"})).json()
    text = {"segments": [{"kind": "text", "text": "Un vieux veilleur de laverie"}]}
    r = await api.post(
        f"/universes/{u['id']}/explorations",
        json={"kind": kind, "brief": {"prompt": text, "asset_ids": []}},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    found: dict[str, Any] = r.json()
    return found


async def start(api: httpx.AsyncClient, exploration_id: str, **envelope: Any) -> dict[str, Any]:
    r = await api.post(
        f"/explorations/{exploration_id}/autopilot",
        json={"budget_usd": 2, **envelope},
        headers=key(),
    )
    assert r.status_code == 202, r.text
    run: dict[str, Any] = r.json()
    return run


async def until(
    api: httpx.AsyncClient, run_id: str, done: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    run: dict[str, Any] = {}
    for _ in range(600):
        run = (await api.get(f"/autopilot-runs/{run_id}")).json()
        if done(run):
            return run
        await asyncio.sleep(0.05)
    raise AssertionError(f"the run stays {run['status']}: {run['steps']} {run['stop']}")


async def at_rest(api: httpx.AsyncClient, run_id: str) -> dict[str, Any]:
    return await until(api, run_id, lambda r: r["status"] not in ("running", "paused"))


async def made(api: httpx.AsyncClient, exploration_id: str) -> list[dict[str, Any]]:
    """The exploration's generations, first to last."""
    r = await api.get("/generations", params={"exploration_id": exploration_id, "limit": 100})
    return list(reversed(r.json()["items"]))


async def over(api: httpx.AsyncClient, workflow_id: str) -> None:
    for _ in range(100):
        if not (await api.get(f"/workflows/{workflow_id}")).json()["running"]:
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"{workflow_id} still runs")


def step(run: dict[str, Any], name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(s for s in run["steps"] if s["key"] == name)
    return found


async def test_from_a_description_to_the_references_then_the_voices(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    async with studio(db, object_store, temporal_client, migrated_url) as api:
        arthur = await described(api)
        r = await api.post(f"/explorations/{arthur['id']}/autopilot/estimate")
        assert r.status_code == 200, r.text
        estimate = r.json()
        assert [(s["key"], s["needed"], s["actions"]) for s in estimate["steps"]] == [
            ("profile", True, 1),
            ("concepts", True, 2),
            ("sheet", True, 6),
            ("voices", True, 1),
        ]
        assert estimate["steps"][2]["usd"] == 0.24
        assert estimate["suggested_budget_usd"] >= estimate["usd"] / 0.8

        run = await start(api, arthur["id"])
        assert (run["status"], run["exploration_id"]) == ("running", arthur["id"])
        run = await at_rest(api, run["id"])

        # It stops at the references, a person's decision: nothing is approved nor official.
        assert (run["status"], run["stop"]["reason"], run["ready"]) == (
            "stopped",
            "references",
            False,
        )
        assert [(s["key"], s["status"]) for s in run["steps"]] == [
            ("profile", "done"),
            ("concepts", "done"),
            ("sheet", "done"),
            ("voices", "planned"),
        ]
        assert [s["actions"] for s in run["steps"]] == [1, 2, 6, 0]
        assert step(run, "concepts")["note"] == "Image 4 : fidèle"

        generations = await made(api, arthur["id"])
        assert [(g["operator"], g["status"]) for g in generations] == [
            ("generate", "completed")
        ] * 7
        concepts, views = generations[0], generations[1:]
        assert [o["state"] for o in concepts["outputs"]] == ["new", "new", "kept", "kept"]
        exploration = (await api.get(f"/explorations/{arthur['id']}")).json()
        assert exploration["concept_asset_id"] == concepts["outputs"][3]["asset"]["id"]
        assert (exploration["title"], exploration["mode"]) == ("Arthur Penn", "autopilot")
        assert [g["sheet"]["cells"][0]["attrs"]["view_yaw"] for g in views] == [
            0, -45, 45, -90, 90, 180,
        ]  # fmt: skip

        entity_id = arthur["entity_id"]
        entity = (await api.get(f"/entities/{entity_id}")).json()["entity"]
        assert (entity["name"], entity["slug"], entity["lifecycle"]) == (
            "Arthur Penn",
            "arthur-penn",
            "draft",
        )
        async with db.session() as s:
            items = list(
                await s.scalars(
                    select(models.CapsuleItem).where(
                        models.CapsuleItem.entity_id == uuid.UUID(entity_id)
                    )
                )
            )
            assert [(i.role, i.status, i.is_anchor) for i in items] == [
                ("anchor", "candidate", False)
            ]
            ledger = models.CostLedgerEntry
            spent = await s.scalar(
                select(func.sum(ledger.usd)).where(
                    ledger.autopilot_run_id == uuid.UUID(run["id"]), ledger.kind == "settlement"
                )
            )
        assert spent is not None and abs(float(spent) - run["budget"]["spent_usd"]) < 1e-9
        assert run["budget"]["spent_usd"] > 0.40 and run["budget"]["reserved_usd"] == 0
        assert abs(sum(st["cost_usd"] for st in run["steps"]) - float(spent)) < 1e-6

        # The stop is in the conversation of the exploration, and among the runs to handle.
        thread = (
            await api.get(
                "/chat/messages",
                params={
                    "universe_id": arthur["universe_id"],
                    "exploration_id": arthur["id"],
                    "workspace": "lab",
                },
            )
        ).json()
        assert thread[-1]["cards"][0]["kind"] == "autopilot"
        assert "à vous de valider" in thread[-1]["text"]
        listed = (
            await api.get("/autopilot-runs", params={"universe_id": arthur["universe_id"]})
        ).json()
        assert [i["id"] for i in listed["items"]] == [run["id"]]

        # Not before a person approved one.
        go_on = f"/autopilot-runs/{run['id']}/continue"
        r = await api.post(go_on, json={}, headers=key())
        assert r.status_code == 409, r.text
        front = views[0]["outputs"][0]
        r = await api.post(
            f"/explorations/{arthur['id']}/character-sheet/cells/views/front/approve",
            json={"output_id": front["id"], "confirm": True},
        )
        assert r.status_code == 200, r.text
        assert (await api.get(f"/autopilot-runs/{run['id']}")).json()["ready"] is True
        r = await api.post(go_on, json={}, headers=key())
        assert r.status_code == 202, r.text
        run = await at_rest(api, run["id"])
        assert (run["status"], run["stop"]["reason"]) == ("completed", "canon")
        assert step(run, "voices")["status"] == "done"
        voices = (await made(api, arthur["id"]))[-1]
        assert (voices["media"], voices["operator"], len(voices["outputs"])) == (
            "audio",
            "voice_design",
            3,
        )
        entity = (await api.get(f"/entities/{entity_id}")).json()["entity"]
        assert entity["lifecycle"] == "draft"  # the canon stays a person's decision


async def test_it_stops_at_80_percent_of_its_envelope(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    async with studio(db, object_store, temporal_client, migrated_url) as api:
        arthur = await described(api)
        run = await start(api, arthur["id"], budget_usd=0.4)
        run = await at_rest(api, run["id"])
        assert (run["status"], run["stop"]["reason"]) == ("stopped", "envelope")
        assert run["stop"]["step"] == "sheet" and "enveloppe" in run["stop"]["title"]
        # Four concepts and three or four views: past 0.32 $, never past the 0.40 $ given.
        assert 0.32 <= run["budget"]["spent_usd"] <= 0.4
        before = len(await made(api, arthur["id"]))
        assert before < 7

        go_on = f"/autopilot-runs/{run['id']}/continue"
        r = await api.post(go_on, json={}, headers=key())
        assert r.status_code == 422, r.text
        assert r.json()["field"] == "budget_usd"
        r = await api.post(go_on, json={"budget_usd": 2}, headers=key())
        assert r.status_code == 202, r.text
        run = await at_rest(api, run["id"])
        assert run["stop"]["reason"] == "references"
        assert len(await made(api, arthur["id"])) == 7  # it went on, it did not start again

        async with db.session() as s:
            g = models.Generation
            total = await s.scalar(
                select(func.sum(g.cost_usd)).where(g.exploration_id == uuid.UUID(arthur["id"]))
            )
        assert total == Decimal("0.40")


async def test_pause_submits_nothing_and_an_instruction_changes_what_follows(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    async with studio(db, object_store, temporal_client, migrated_url, latency_s=0.4) as api:
        arthur = await described(api)
        run = await start(api, arthur["id"])
        signal = f"/workflows/{run['workflow_id']}/signal"
        await until(api, run["id"], lambda r: len(step(r, "sheet")["generation_ids"]) == 1)

        r = await api.post(signal, json={"signal": "pause"})
        assert r.status_code == 202, r.text
        assert (r.json()["running"], r.json()["paused"]) == (True, True)
        assert (await api.get(f"/autopilot-runs/{run['id']}")).json()["status"] == "paused"
        await asyncio.sleep(1.2)  # the view under way ends, or waits; no other is submitted
        paused = await made(api, arthur["id"])
        for _ in range(200):  # however long a busy machine takes to end it
            if all(g["status"] in ("queued", "completed") for g in paused):
                break
            await asyncio.sleep(0.05)
            paused = await made(api, arthur["id"])
        sent = [g for g in paused if g["sheet"] and g["status"] != "queued"]
        assert len(sent) <= 1
        await asyncio.sleep(1.0)
        again = await made(api, arthur["id"])
        assert [(g["id"], g["status"]) for g in again] == [(g["id"], g["status"]) for g in paused]
        assert (await api.get(f"/workflows/{run['workflow_id']}")).json()["paused"] is True

        r = await api.post(signal, json={"signal": "amend", "instruction": "une casquette rouge"})
        assert r.status_code == 202, r.text
        r = await api.post(signal, json={"signal": "resume"})
        assert r.status_code == 202, r.text
        run = await at_rest(api, run["id"])
        assert run["stop"]["reason"] == "references"
        assert run["instruction"] == "une casquette rouge"
        views = [g for g in await made(api, arthur["id"]) if g["sheet"]]
        assert len(views) == 6
        prompts = [
            (await api.get(f"/generations/{g['id']}")).json()["request"]["prompt"] for g in views
        ]
        told = ["une casquette rouge" in p for p in prompts]
        assert told[1:] == [True] * 5 and told[0] == (not sent)
        assert all(p.count("casquette") <= 1 for p in prompts)


async def test_a_person_takes_the_journey_back(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    async with studio(db, object_store, temporal_client, migrated_url, latency_s=0.3) as api:
        arthur = await described(api)
        run = await start(api, arthur["id"])
        # One conductor at a time.
        r = await api.post(
            f"/explorations/{arthur['id']}/autopilot", json={"budget_usd": 1}, headers=key()
        )
        assert r.status_code == 409, r.text
        await until(api, run["id"], lambda r: len(step(r, "sheet")["generation_ids"]) == 1)
        r = await api.patch(
            f"/explorations/{arthur['id']}", json={"mode": "copilot"}, headers=key()
        )
        assert r.status_code == 200 and r.json()["mode"] == "copilot"
        run = (await api.get(f"/autopilot-runs/{run['id']}")).json()
        assert run["status"] == "cancelled" and run["ended_at"] is not None
        await over(api, run["workflow_id"])
        views = [g for g in await made(api, arthur["id"]) if g["sheet"]]
        assert len(views) == 1 and views[0]["status"] in ("completed", "cancelled")
        # And it can be given back: a new run goes on from where the journey stands.
        run = await at_rest(api, (await start(api, arthur["id"]))["id"])
        assert run["stop"]["reason"] == "references"
        assert [s["status"] for s in run["steps"]][:2] == ["done", "done"]


async def test_it_stops_on_the_concept_when_asked_and_on_what_claude_cannot_do(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    async with studio(db, object_store, temporal_client, migrated_url) as api:
        arthur = await described(api)
        run = await start(api, arthur["id"], stop_on=["concept", "doubt"])
        run = await at_rest(api, run["id"])
        assert (run["stop"]["reason"], run["ready"]) == ("concept", False)
        [concepts] = await made(api, arthur["id"])
        r = await api.post(
            f"/explorations/{arthur['id']}/concept",
            json={"output_id": concepts["outputs"][0]["id"]},
            headers=key(),
        )
        assert r.status_code == 200, r.text
        r = await api.post(f"/autopilot-runs/{run['id']}/continue", json={}, headers=key())
        assert r.status_code == 202, r.text
        run = await at_rest(api, run["id"])
        assert run["stop"]["reason"] == "references"
        assert len(await made(api, arthur["id"])) == 7

    mute = FakeLLM().on(purpose="assist.structure_profile", respond={"name": ""})
    async with studio(db, object_store, temporal_client, migrated_url, llm=mute) as api:
        other = await described(api)
        run = await at_rest(api, (await start(api, other["id"]))["id"])
        assert (run["status"], run["stop"]["reason"]) == ("stopped", "failed")
        assert await made(api, other["id"]) == []


async def test_an_instruction_reaches_the_cells_of_a_sheet_not_started(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    """`amend` on CharacterSheetWorkflow, by the id its job card carries."""
    async with studio(db, object_store, temporal_client, migrated_url, latency_s=0.4) as api:
        arthur = await described(api)
        run = await at_rest(
            api, (await start(api, arthur["id"], steps=["profile", "concepts"]))["id"]
        )
        assert run["stop"]["reason"] == "references"
        r = await api.post(
            f"/explorations/{arthur['id']}/character-sheet",
            json={"backend_id": "fake.image", "sets": [{"set": "views"}]},
            headers=key(),
        )
        assert r.status_code == 202, r.text
        ids = [g["id"] for g in r.json()["generations"]]
        jobs = (await api.get("/jobs")).json()
        [workflow_id] = {j["workflow_id"] for j in jobs if j["id"] in ids}
        assert workflow_id == f"character-sheet-{r.json()['sheet_id']}"
        r = await api.post(
            f"/workflows/{workflow_id}/signal",
            json={"signal": "amend", "instruction": "fond gris"},
        )
        assert r.status_code == 202, r.text
        for _ in range(200):
            views = [(await api.get(f"/generations/{i}")).json() for i in ids]
            if all(v["status"] == "completed" for v in views):
                break
            await asyncio.sleep(0.1)
        told = ["fond gris" in v["request"]["prompt"] for v in views]
        assert told[-4:] == [True] * 4
        await over(api, workflow_id)
        r = await api.post(f"/workflows/{workflow_id}/signal", json={"signal": "pause"})
        assert r.status_code == 409, r.text
        r = await api.post(f"/workflows/lab-generation-{ids[0]}/signal", json={"signal": "pause"})
        assert r.status_code == 422  # one image: there is nothing to pause
