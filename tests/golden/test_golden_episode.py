"""M8-06, the golden episode: from an idea to the files to publish, on fakes, without a cent.

A person's evening through the API the screens use, on the real workflows: the demo universe,
one idea, every paid step priced then launched, the three gates, the takes kept. It checks
the statuses the episode goes through, the files it leaves, what the canon learns, and that
the ledger holds exactly what was shown. Any address outside this machine is refused.

Run it with `uv run python scripts/run_golden_episode.py` (`--out` keeps the files).
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from temporalio.client import Client

from scripts.fake_showrunner import with_showrunner
from services.api.main import create_app
from services.worker.main import build_worker, studio_deps
from studio_core.assets import ObjectStore
from studio_core.config import MediaConfig, load_workflows_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.deps import StudioDeps
from studio_core.lab.launcher import TemporalLauncher
from studio_core.ledger.projections import Projector
from studio_core.ledger.store import MAIN
from studio_core.media import MediaTools
from studio_core.media.synth import solid_png
from studio_core.providers.fake import FakeLLM
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.golden
CONFIG = Path(__file__).resolve().parents[2] / "config"
MEDIA = MediaTools(MediaConfig())
IDEA = "Mira trouve une lettre dans une machine à laver"
PATIENCE_S = 180
PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")


@pytest.fixture(autouse=True)
def only_this_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """A provider reached by mistake fails here, before it costs anything."""
    real = socket.getaddrinfo

    def local(host: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        found = real(host, *args, **kwargs) if name in (None, "", "localhost") else None
        if found is None:
            try:
                address = ipaddress.ip_address(name)
            except ValueError:
                raise AssertionError(f"the golden episode called {name}") from None
            if not (address.is_loopback or address.is_private or address.is_unspecified):
                raise AssertionError(f"the golden episode called {name}")
            found = real(host, *args, **kwargs)
        return found

    for name in PROXIES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setattr(socket, "getaddrinfo", local)


class Creator:
    """The person at their screen. They remember every status they saw."""

    def __init__(self, api: httpx.AsyncClient, deps: StudioDeps) -> None:
        self.api = api
        self.deps = deps
        self.id = ""
        self.seen: list[str] = []
        self.accepted_usd = 0.0

    async def ok(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        headers = {"Idempotency-Key": str(uuid.uuid4())} if method == "POST" else {}
        if method == "POST" and body is None:
            body = {}
        r = await self.api.request(method, path.format(id=self.id), json=body, headers=headers)
        assert r.status_code < 300, f"{method} {path}: {r.status_code} {r.text}"
        return r.json()

    async def until(self, status: str, waits: str | None) -> dict[str, Any]:
        """Looks at the episode until it waits for them there."""
        deadline = asyncio.get_running_loop().time() + PATIENCE_S
        now: dict[str, Any] = {}
        while asyncio.get_running_loop().time() < deadline:
            now = await self.ok("GET", "/episodes/{id}")
            if not self.seen or self.seen[-1] != now["status"]:
                self.seen.append(now["status"])
            assert now["problem"] is None, now["problem"]
            if (now["status"], now["waits"], now["doing"]) == (status, waits, None):
                return now
            await asyncio.sleep(0.05)
        raise AssertionError(f"waited for {status}/{waits}, still at {now}")

    async def launch(self, step: str) -> None:
        """The price first, then the launch that accepts it."""
        price = await self.ok("POST", f"/episodes/{{id}}/steps/{step}/estimate")
        self.accepted_usd += price["max_usd"]
        accepted = {"confirm_usd": price["estimated_usd"]}
        await self.ok("POST", f"/episodes/{{id}}/steps/{step}", accepted)

    async def approve(self, gate: str) -> None:
        await self.ok("POST", f"/episodes/{{id}}/gates/{gate}", {"decision": "approve"})

    async def give_images(self, entity_id: str) -> list[str]:
        """Three approved references, the first one official. Their asset ids."""
        given = []
        for n, colour in enumerate([(230, 180, 60), (200, 150, 40), (240, 200, 90)]):
            async with self.deps.db.session() as s:
                stored = await self.deps.assets(s).put(
                    solid_png(768, 1024, colour), mime="image/png"
                )
                asset_id = str(stored.asset.id)
            await self.ok(
                "POST",
                f"/entities/{entity_id}/capsule",
                {"asset_id": asset_id, "role": "anchor" if n == 0 else "view", "approve": True},
            )
            given.append(asset_id)
        return given


@pytest.fixture
async def creator(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> AsyncIterator[Creator]:
    queue = f"golden-{uuid.uuid4().hex[:8]}"

    async def connect() -> Client:
        return temporal_client

    settings, llm = make_settings(migrated_url), with_showrunner(FakeLLM(usd_per_1k_tokens=0.01))
    launcher = TemporalLauncher(connect, task_queue=queue, config=load_workflows_config(CONFIG))
    app = create_app(
        settings=settings, db=db, store=object_store, launcher=launcher, assist_llm=llm
    )
    deps = studio_deps(settings, db, object_store, llm=llm)
    headers = {"Authorization": f"Bearer {make_token()}"}
    transport = httpx.ASGITransport(app=app)
    async with (
        build_worker(temporal_client, queue, deps),
        httpx.AsyncClient(
            transport=transport, base_url="http://test/api/v1", headers=headers
        ) as api,
    ):
        yield Creator(api, deps)


async def test_the_golden_episode(creator: Creator, tmp_path: Path) -> None:
    me = creator
    demo = (await me.ok("POST", "/universes/demo"))["universe"]
    people = (await me.ok("GET", f"/universes/{demo['id']}/entities?kind=character"))["items"]
    mira = next(e for e in people if e["slug"] == "mira")
    images = await me.give_images(mira["id"])

    # ----- an idea, then the script, which changes the canon of its episode alone
    wanted = {"intent": IDEA, "target_seconds": 20}
    made = await me.ok("POST", f"/universes/{demo['id']}/episodes", wanted)
    me.id = made["id"]
    await me.until("draft", "script")
    await me.launch("script")
    script = await me.until("script_review", "script_gate")
    assert script["story"]["logline"] == IDEA and len(script["story"]["scenes"]) == 2
    secret = f"secret-{made['number']}"
    async with me.deps.db.session() as s:
        world = await Projector(s).world(uuid.UUID(demo["id"]), branch=MAIN)
        assert secret not in world.facts
    await me.approve("script")

    # ----- its shots, their images and voices, the animatic
    await me.until("blocking", "storyboard")
    await me.launch("storyboard")
    await me.until("animatic_review", "animatic_gate")
    board = await me.ok("GET", "/episodes/{id}/storyboard")
    assert board["animatic_current"] and all(s["image"] for s in board["shots"])
    drawn_from = {
        r["reference"]["item"]["asset_id"] for shot in board["shots"] for r in shot["references"]
    }
    assert drawn_from & set(images), "Mira's references never reached an image"
    await me.approve("animatic")

    # ----- its clips, each take kept by a person
    await me.until("generating", "clips")
    await me.launch("clips")
    await me.until("generating", "takes")
    clips = (await me.ok("GET", "/episodes/{id}/clips"))["clips"]
    shots = {shot["key"]: shot for shot in board["shots"]}
    assert len(clips) == len(shots)
    for clip in clips:
        [take] = clip["takes"]
        assert take["status"] == "needs_review"
        generation = await me.ok("GET", f"/generations/{take['generation_id']}")
        assert generation["backend_id"] == "fake.video"
        # It starts from the validated image of its shot, alone, and hears whoever speaks.
        [shot] = [shots[key] for key in clip["unit"]["shots"]]
        sent = [r["item"] for r in generation["spec"]["references"]]
        assert [i["asset_id"] for i in sent if i["media"] == "image"] == [shot["image"]["id"]]
        speakers = {line["speaker"]["entity_id"] for line in shot["shot"]["dialogue"]}
        assert {i["entity"]["entity_id"] for i in sent if i["media"] == "audio"} == speakers
        kept = {"item_type": "take", "item_id": take["id"], "verdict": "accept"}
        await me.ok("POST", "/reviews", kept)

    # ----- the film, approved: the episode is out
    film = await me.until("final_review", "final_gate")
    montage = await me.ok("GET", "/episodes/{id}/montage")
    assert montage["complete"] and all(o["preview"] for o in montage["openings"])
    await me.approve("final")
    out = await me.until("published", None)
    assert out["published_at"] and out["title"] == film["title"]

    passed = ["draft", "script_review", "blocking", "animatic_review", "generating"]
    passed += ["final_review", "publishing", "published"]
    assert [s for s in me.seen if s in passed] == passed, me.seen

    # ----- its files, whole and playable
    files = {f["key"]: f for f in (await me.ok("GET", "/episodes/{id}/montage"))["files"]}
    assert set(files) == {"direct", "close", "moment", "clean", "subtitles", "timeline"}
    keep = Path(os.environ["GOLDEN_OUT"]) if os.environ.get("GOLDEN_OUT") else tmp_path
    await asyncio.to_thread(keep.mkdir, parents=True, exist_ok=True)
    for key, file in files.items():
        async with me.deps.db.session() as s:
            asset = await s.get_one(models.Asset, uuid.UUID(file["asset"]["id"]))
        path = keep / file["name"]
        await me.deps.store.download(asset.storage_key, path)
        if key in ("direct", "close", "moment", "clean"):
            info = await MEDIA.probe(path)
            assert (info.width, info.height, info.has_audio) == (1080, 1920, True)
            lead = 2 if key == "moment" else 0
            assert info.duration_ms is not None
            assert info.duration_ms / 1000 == pytest.approx(montage["seconds"] + lead, abs=0.1)
    said = await asyncio.to_thread((keep / files["subtitles"]["name"]).read_text)
    assert "Tu as entendu ça ?" in said

    # ----- what it tells is now true for every episode after it
    async with me.deps.db.session() as s:
        world = await Projector(s).world(uuid.UUID(demo["id"]), branch=MAIN)
        assert secret in world.facts
        # ----- and the ledger holds what was announced, nothing left reserved
        c = models.CostLedgerEntry
        settled = await s.scalar(
            select(func.sum(c.usd)).where(c.episode_id == uuid.UUID(me.id), c.kind == "settlement")
        )
    assert float(settled or 0) == pytest.approx(out["budget"]["spent_usd"], abs=0.005)
    assert 0 < out["budget"]["spent_usd"] <= me.accepted_usd
    assert out["budget"]["reserved_usd"] == 0
