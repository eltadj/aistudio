"""L2-09: the Autopilot's routes and the signals of a workflow (docs/plan.md 12 and 16).

What a person allows, decides and interrupts; the workflow itself runs in
tests/workflows/test_lab_autopilot.py.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from services.api.main import create_app
from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import BudgetExceeded
from studio_core.lab.autopilot import AutopilotService
from studio_core.lab.backends import BackendPool
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.fake import FakeAudioBackend, FakeImageBackend, FakeLLM
from tests.conftest import make_settings, make_token
from tests.integration.conftest import CAPS, Lab, RecordingLauncher
from tests.integration.test_lab_api import exploration, key, universe

pytestmark = pytest.mark.integration

PERSON = {"Authorization": f"Bearer {make_token()}"}
AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:art-director'})}"}
BRIEF = {"prompt": {"segments": [{"kind": "text", "text": "Un vieux gardien de nuit"}]}}
ENVELOPE = {"budget_usd": 2, "max_steps": 12, "stop_on": ["doubt"]}


@pytest.fixture
async def studio(db: Database, migrated_url: str, object_store: ObjectStore) -> AsyncIterator[Lab]:
    """The Lab with a Claude and the three fakes: what the Autopilot needs to price a run."""
    launcher = RecordingLauncher()
    app = create_app(
        settings=make_settings(migrated_url),
        db=db,
        store=object_store,
        launcher=launcher,
        assist_llm=FakeLLM(usd_per_1k_tokens=0.001),
    )
    image = FakeImageBackend(CAPS.get("fake.image"), cost_usd_per_image=0.04)
    audio = FakeAudioBackend(CAPS.get("fake.audio"), cost_usd_per_1k_chars=0.1)
    app.state.backends = BackendPool(
        CAPS, include_fakes=True, adapters={"fake.image": image, "fake.audio": audio}
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=PERSON
    ) as client:
        yield Lab(client, app, launcher, image, None)  # type: ignore[arg-type]


async def described(api: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    uid = await universe(api)
    x = await exploration(api, uid, title="Arthur", **body)
    r = await api.patch(f"/explorations/{x['id']}", json={"brief": BRIEF}, headers=key())
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def started(api: httpx.AsyncClient, exploration_id: str, **changes: Any) -> dict[str, Any]:
    r = await api.post(
        f"/explorations/{exploration_id}/autopilot", json={**ENVELOPE, **changes}, headers=key()
    )
    assert r.status_code == 202, r.text
    return r.json()  # type: ignore[no-any-return]


async def stop(db: Database, run_id: str, reason: str, step: str = "sheet") -> None:
    async with db.session() as s:
        run = await s.get(models.AutopilotRun, uuid.UUID(run_id))
        assert run is not None
        run.status = "stopped"
        run.stop = {
            "reason": reason,
            "step": step,
            "title": "Arrêt",
            "detail": "",
            "output_ids": [],
            "at": "2026-12-22T10:00:00+00:00",
        }


async def test_an_envelope_is_proposed_from_what_each_step_costs(studio: Lab, db: Database) -> None:
    x = await described(studio.api)
    assert (await studio.api.get(f"/explorations/{x['id']}/autopilot")).json() is None
    r = await studio.api.post(f"/explorations/{x['id']}/autopilot/estimate")
    assert r.status_code == 200, r.text
    plan = r.json()
    steps = {s["key"]: s for s in plan["steps"]}
    assert list(steps) == ["profile", "concepts", "sheet", "voices"]
    assert all(s["needed"] for s in plan["steps"])
    assert steps["sheet"]["actions"] == 6 and abs(steps["sheet"]["usd"] - 0.24) < 1e-9
    assert steps["concepts"]["usd"] > 4 * 0.04  # the images, and Claude's ranking
    assert abs(plan["usd"] - sum(s["usd"] for s in plan["steps"])) < 1e-9
    # Room to finish before the stop at 80 %.
    assert plan["suggested_budget_usd"] * plan["stop_at"] >= plan["usd"]
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(models.AutopilotRun)) == 0


async def test_a_start_needs_a_person_a_description_and_no_other_run(
    studio: Lab, db: Database
) -> None:
    api = studio.api
    uid = await universe(api)
    empty = await exploration(api, uid, title="Vide")
    path = f"/explorations/{empty['id']}/autopilot"
    r = await api.post(path, json=ENVELOPE, headers=key())
    assert (r.status_code, r.json()["field"]) == (422, "brief")
    for bad in ({"budget_usd": 0}, {**ENVELOPE, "steps": []}, {**ENVELOPE, "stop_on": ["never"]}):
        assert (await api.post(path, json=bad, headers=key())).status_code == 422

    x = await described(api)
    path = f"/explorations/{x['id']}/autopilot"
    r = await api.post(path, json=ENVELOPE, headers={**key(), **AGENT})
    assert r.status_code == 403, r.text  # an agent never gives itself a budget

    headers = key()
    first = await api.post(path, json=ENVELOPE, headers=headers)
    assert first.status_code == 202, first.text
    run = first.json()
    assert studio.launcher.autopilots == [uuid.UUID(run["id"])]
    assert run["status"] == "running" and run["budget"]["cap_usd"] == 2
    assert run["workflow_id"] == f"lab-autopilot-{run['id']}"
    replay = await api.post(path, json=ENVELOPE, headers=headers)
    assert replay.json()["id"] == run["id"] and len(studio.launcher.autopilots) == 1
    r = await api.post(path, json=ENVELOPE, headers=key())
    assert r.status_code == 409, r.text
    # The exploration says its mode; the run is listed among the ones to follow.
    assert (await api.get(f"/explorations/{x['id']}")).json()["mode"] == "autopilot"
    listed = (await api.get("/autopilot-runs", params={"universe_id": x["universe_id"]})).json()
    assert [i["id"] for i in listed["items"]] == [run["id"]]


async def test_a_run_that_cannot_start_is_closed_and_can_be_asked_again(studio: Lab) -> None:
    x = await described(studio.api)
    studio.launcher.down = True
    path = f"/explorations/{x['id']}/autopilot"
    r = await studio.api.post(path, json=ENVELOPE, headers=key())
    assert r.status_code == 503, r.text
    assert (await studio.api.get(path)).json()["status"] == "cancelled"
    studio.launcher.down = False
    assert (await started(studio.api, x["id"]))["status"] == "running"


async def test_signals_pause_amend_and_take_back_a_run(studio: Lab) -> None:
    api, launcher = studio.api, studio.launcher
    x = await described(api)
    run = await started(api, x["id"])
    signal = f"/workflows/{run['workflow_id']}/signal"

    r = await api.post(signal, json={"signal": "pause"})
    assert r.status_code == 202, r.text
    assert r.json()["paused"] is True and "amend" in r.json()["signals"]
    path = f"/autopilot-runs/{run['id']}"
    assert (await api.get(path)).json()["status"] == "paused"
    assert (await api.post(signal, json={"signal": "amend"})).status_code == 422
    r = await api.post(signal, json={"signal": "amend", "instruction": "  une  casquette rouge "})
    assert r.status_code == 202, r.text
    assert (await api.get(path)).json()["instruction"] == "une casquette rouge"
    r = await api.post(signal, json={"signal": "resume"}, headers=AGENT)
    assert r.status_code == 403
    await api.post(signal, json={"signal": "resume"})
    assert (await api.get(path)).json()["status"] == "running"
    wid = run["workflow_id"]
    assert launcher.sent == [
        (wid, "pause"),
        (wid, "amend", "une casquette rouge"),
        (wid, "resume"),
    ]

    # « Reprendre la main » from the mode switcher: the run ends, what it made stays.
    r = await api.patch(f"/explorations/{x['id']}", json={"mode": "copilot"}, headers=key())
    assert r.status_code == 200, r.text
    assert (await api.get(path)).json()["status"] == "cancelled"
    assert launcher.sent[-1] == (wid, "set_mode", "copilot")
    r = await api.post(signal, json={"signal": "amend", "instruction": "un chapeau"})
    assert r.status_code == 409, r.text
    # Nothing of the kind exists.
    assert (await api.get("/workflows/unknown-1")).status_code == 404
    assert (await api.get(f"/workflows/lab-autopilot-{uuid.uuid4()}")).status_code == 404


async def test_a_stopped_run_goes_on_once_its_reason_is_lifted(studio: Lab, db: Database) -> None:
    api = studio.api
    x = await described(api)
    run = await started(api, x["id"])
    path = f"/autopilot-runs/{run['id']}"
    r = await api.post(f"{path}/continue", json={}, headers=key())
    assert r.status_code == 409, r.text  # it is not stopped

    # The references are a person's: nothing goes on before one is validated.
    await stop(db, run["id"], "references")
    shown = (await api.get(path)).json()
    assert shown["ready"] is False and shown["stop"]["reason"] == "references"
    r = await api.post(f"{path}/continue", json={}, headers=key())
    assert r.status_code == 409, r.text

    # An envelope used up: a larger one is needed, the same one changes nothing.
    async with BudgetGuard(db, studio.app.state.budget_config).spend(
        provider="fake.image",
        usd=Decimal("1.7"),
        units=40,
        unit="image",
        scope="lab",
        autopilot_run_id=uuid.UUID(run["id"]),
    ):
        pass
    await stop(db, run["id"], "envelope")
    assert (await api.get(path)).json()["budget"]["spent_usd"] == 1.7
    r = await api.post(f"{path}/continue", json={}, headers=key())
    assert (r.status_code, r.json()["field"]) == (422, "budget_usd")
    r = await api.post(f"{path}/continue", json={"budget_usd": 5}, headers={**key(), **AGENT})
    assert r.status_code == 403, r.text
    r = await api.post(f"{path}/continue", json={"budget_usd": 5}, headers=key())
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "running" and r.json()["budget"]["cap_usd"] == 5
    assert studio.launcher.autopilots == [uuid.UUID(run["id"])] * 2

    # A doubt accepted, with other words for what follows.
    await stop(db, run["id"], "doubt")
    r = await api.post(f"{path}/continue", json={"instruction": "de face"}, headers=key())
    assert r.status_code == 202 and r.json()["instruction"] == "de face"


async def test_the_envelope_is_a_cap_of_the_budget_guard(studio: Lab, db: Database) -> None:
    """Even a call the run would forget to check is refused past its envelope."""
    x = await described(studio.api)
    run = await started(studio.api, x["id"], budget_usd=0.5)
    guard = BudgetGuard(db, studio.app.state.budget_config)
    run_id = uuid.UUID(run["id"])

    async def reserve(usd: str) -> None:
        async with guard.spend(
            provider="fake.image",
            usd=Decimal(usd),
            units=1,
            unit="image",
            scope="lab",
            autopilot_run_id=run_id,
        ) as spend:
            spend.record(Decimal(usd), units=1)

    await reserve("0.4")
    with pytest.raises(BudgetExceeded) as refused:
        await reserve("0.2")
    assert refused.value.extra["scope"] == "envelope"
    usage = await guard.envelope(run_id)
    assert (usage.spent_usd, usage.reserved_usd) == (Decimal("0.4"), Decimal(0))


async def test_reading_a_locked_run_leaves_its_ledger_free(studio: Lab, db: Database) -> None:
    """`decide` holds the run while the guard writes ledger rows of it in its own transaction:
    a stronger lock made the two wait for each other."""
    x = await described(studio.api)
    run = await started(studio.api, x["id"])
    guard = BudgetGuard(db, studio.app.state.budget_config)
    async with db.session() as s:
        service = AutopilotService.__new__(AutopilotService)
        service.session = s
        held = await service.get(uuid.UUID(run["id"]), lock=True)
        async with guard.spend(
            provider="fake.image",
            usd=Decimal("0.01"),
            units=1,
            unit="image",
            scope="lab",
            autopilot_run_id=held.id,
        ) as spend:
            spend.record(Decimal("0.01"), units=1)
