"""L1-03: LabGenerationWorkflow on a real Temporal server, with fake back ends.

N outputs give N assets; a content-policy refusal is a readable failure, never retried;
a cancel before submission releases the reservation; a failing submit leaves the request
and its hash written; a Lab cap too low blocks the generation before any call.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from temporalio.client import Client

from services.worker.main import build_worker
from studio_core.assets import AssetService, ObjectStore
from studio_core.config import (
    BudgetConfig,
    LabGenerationConfig,
    RetryConfig,
    WorkflowsConfig,
    load_assets_config,
    load_ui_config,
)
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, SpecReference
from studio_core.lab.backends import Backend, BackendPool
from studio_core.lab.explorations import ExplorationService
from studio_core.lab.generations import GenerationService
from studio_core.lab.orchestration import (
    LAB_GENERATION_WORKFLOW,
    LabGenerationInput,
    lab_generation_workflow_id,
)
from studio_core.lab.runner import LabDeps
from studio_core.media import MediaTools
from studio_core.media.fingerprint import band_values, fingerprint_png
from studio_core.providers.base import ErrorCode, request_hash
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.explain import explain
from studio_core.providers.fake import FakeFailures, FakeImageBackend, FakeVideoBackend
from studio_core.providers.registry import load_capabilities
from studio_core.realtime import RealtimeHub, StreamEvent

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
BUDGET = BudgetConfig(
    daily_cap_usd=Decimal(100), lab_daily_cap_usd=Decimal(30), llm_tokens_per_episode=1
)


def image_spec(n: int = 3, **changes: Any) -> GenerationSpec:
    values: dict[str, Any] = {
        "media": "image",
        "operator": "generate",
        "backend_id": "fake.image",
        "prompt": "Zoé, yellow raincoat, bob cut, three-quarter view",
        "params": {"size": "512x512"},
        "n_outputs": n,
    }
    return GenerationSpec(**{**values, **changes})


def video_spec(duration: int = 4) -> GenerationSpec:
    return GenerationSpec(
        media="video",
        operator="generate",
        backend_id="fake.video",
        prompt="Zoé runs through the laundromat",
        params={"duration": duration, "ratio": "9:16"},
    )


@dataclass
class Lab:
    db: Database
    store: ObjectStore
    client: Client
    task_queue: str
    deps: LabDeps
    universe_id: uuid.UUID
    exploration_id: uuid.UUID
    events: asyncio.Queue[StreamEvent]

    async def launch(self, spec: GenerationSpec) -> uuid.UUID:
        """What POST /generations writes: the priced spec as a queued generation."""
        async with self.db.session() as s:
            service = GenerationService(s, self.store, self.deps.backends, presign_ttl_s=600)
            exploration = await s.get(models.Exploration, self.exploration_id)
            assert exploration is not None
            priced = await service.price(spec)
            generation = await service.create(exploration, priced, created_by="creator@example.com")
            return generation.id

    async def run(self, generation_id: uuid.UUID, *, cancel_first: bool = False) -> str:
        handle = await self.client.start_workflow(
            LAB_GENERATION_WORKFLOW,
            LabGenerationInput.of(generation_id, FAST),
            id=lab_generation_workflow_id(generation_id),
            task_queue=self.task_queue,
            start_signal="cancel" if cancel_first else None,
        )
        result: str = await asyncio.wait_for(handle.result(), 60)
        return result

    async def generation(self, generation_id: uuid.UUID) -> models.Generation:
        async with self.db.session() as s:
            found = await s.get(models.Generation, generation_id)
            assert found is not None
            return found

    async def outputs(
        self, generation_id: uuid.UUID
    ) -> list[tuple[models.GenerationOutput, models.Asset]]:
        async with self.db.session() as s:
            o, a = models.GenerationOutput, models.Asset
            rows = await s.execute(
                select(o, a)
                .join(a, a.id == o.asset_id)
                .where(o.generation_id == generation_id)
                .order_by(o.index)
            )
            return [(row[0], row[1]) for row in rows]

    async def ledger(self, generation_id: uuid.UUID) -> list[tuple[str, str, Decimal]]:
        async with self.db.session() as s:
            e = models.CostLedgerEntry
            rows = await s.execute(
                select(e.kind, e.scope, e.usd)
                .where(e.generation_id == generation_id)
                .order_by(e.created_at)
            )
            return [(r[0], r[1], r[2]) for r in rows]

    def drain(self) -> list[StreamEvent]:
        found = []
        while not self.events.empty():
            found.append(self.events.get_nowait())
        return found


@asynccontextmanager
async def lab_for(
    db: Database,
    store: ObjectStore,
    client: Client,
    database_url: str,
    *adapters: Backend,
    budget: BudgetConfig = BUDGET,
) -> AsyncIterator[Lab]:
    media = MediaTools(ASSETS.media)
    deps = LabDeps(
        db=db,
        store=store,
        assets_config=ASSETS,
        guard=BudgetGuard(db, budget),
        backends=BackendPool(
            CAPS, include_fakes=True, media=media, adapters={a.backend_id: a for a in adapters}
        ),
        presign_ttl_s=600,
        media=media,
    )
    async with db.session() as s:
        universe = models.Universe(slug=f"moon-{uuid.uuid4().hex[:6]}", name="Moon Laundromat")
        s.add(universe)
        await s.flush()
        exploration = await ExplorationService(s, load_ui_config(CONFIG)).create(
            universe.id, "character", created_by="creator@example.com", title="Zoé"
        )
        universe_id, exploration_id = universe.id, exploration.id
    task_queue = f"test-lab-{uuid.uuid4().hex[:8]}"
    hub = RealtimeHub(database_url)
    try:
        async with hub.subscribe(universe_id) as events, build_worker(client, task_queue, deps):
            yield Lab(db, store, client, task_queue, deps, universe_id, exploration_id, events)
    finally:
        await hub.stop()


def statuses(events: list[StreamEvent], generation_id: uuid.UUID) -> list[str]:
    return [
        e.data["status"]
        for e in events
        if e.type == "generation.updated" and e.data["id"] == str(generation_id)
    ]


async def settle_events() -> None:
    await asyncio.sleep(0.3)  # NOTIFY travels after each commit


# ------------------------------------------------------------------ outputs
async def test_n_outputs_become_n_assets(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    image = FakeImageBackend(CAPS.get("fake.image"), cost_usd_per_image=0.04)
    async with lab_for(db, object_store, temporal_client, migrated_url, image) as lab:
        # A reference image: the request carries a presigned URL to its bytes.
        async with db.session() as s:
            assets = AssetService(
                s, object_store, ASSETS, presign_ttl_s=600, media=MediaTools(ASSETS.media)
            )
            sketch = (
                await assets.put(
                    fingerprint_png(512, 512, (240, 200, 40), band_values(0, "0" * 64)),
                    mime="image/png",
                )
            ).asset
        reference = SpecReference(
            item=ReferenceItem(
                asset_id=sketch.id,
                sha256=sketch.sha256,
                media="image",
                role=RefRole.IDENTITY,
                label="Zoé, sketch",
                reason="imported by the person",
            ),
            source="manual",
            scope="temporary",
        )
        spec = image_spec(3, prompt="Zoé @Image1, yellow raincoat", references=[reference])
        gid = await lab.launch(spec)
        assert await lab.run(gid) == "completed"

        gen = await lab.generation(gid)
        assert (gen.status, gen.attempts, gen.error) == ("completed", 1, None)
        assert gen.request is not None and gen.request_hash == request_hash(gen.request)
        sent = gen.request["references"][0]
        assert sent["sha256"] == sketch.sha256 and sketch.storage_key in sent["url"]
        assert (gen.estimated_usd, gen.cost_usd) == (Decimal("0.12"), Decimal("0.12"))
        assert gen.finished_at is not None and gen.submitted_at is not None

        outputs = await lab.outputs(gid)
        assert [o.index for o, _ in outputs] == [0, 1, 2]
        assert len({a.sha256 for _, a in outputs}) == 3  # three distinct files
        for output, asset in outputs:
            assert output.state == "new"
            assert (asset.kind, asset.mime, asset.width, asset.height) == (
                "image",
                "image/png",
                512,
                512,
            )
            data = await object_store.get_bytes(asset.storage_key)
            assert hashlib.sha256(data).hexdigest() == asset.sha256  # copied to our store
            provenance = asset.meta["provider_output"]
            assert provenance == {
                "backend_id": "fake.image",
                "request_hash": gen.request_hash,
                "index": output.index,
            }
            assert asset.meta["thumbnail_asset_id"]
        assert await lab.ledger(gid) == [
            ("reservation", "lab", Decimal("0.12")),
            ("settlement", "lab", Decimal("0.12")),
        ]

        await settle_events()
        events = lab.drain()
        added = [e for e in events if e.type == "output.added"]
        assert sorted(e.data["index"] for e in added) == [0, 1, 2]
        assert {e.data["asset_id"] for e in added} == {str(a.id) for _, a in outputs}
        assert statuses(events, gid)[0] == "queued" and statuses(events, gid)[-1] == "completed"
        done = [
            e for e in events if e.type == "generation.updated" and e.data["status"] == "completed"
        ]
        assert done[-1].data["settled_usd"] == "0.1200" and done[-1].data["done"] == 3
        assert done[-1].data["label"] == "Image ×3 · Zoé"


async def test_a_video_job_is_submitted_polled_and_collected(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    video = FakeVideoBackend(CAPS.get("fake.video"), polls_until_done=3, cost_usd_per_s=0.05)
    async with lab_for(db, object_store, temporal_client, migrated_url, video) as lab:
        gid = await lab.launch(video_spec(4))
        assert await lab.run(gid) == "completed"
        gen = await lab.generation(gid)
        assert gen.status == "completed" and gen.provider_job_id is not None
        assert len(video.submitted) == 1 and video.submitted[0].request_hash == gen.request_hash
        [(output, asset)] = await lab.outputs(gid)
        assert output.state == "new"
        assert (asset.kind, asset.width, asset.height) == ("video", 720, 1280)
        assert asset.duration_ms is not None and abs(asset.duration_ms - 4000) <= 42
        assert gen.cost_usd == Decimal("0.2")
        await settle_events()
        seen = statuses(lab.drain(), gid)
        assert seen[0] == "queued" and "submitted" in seen and "running" in seen
        assert seen[-1] == "completed"


async def test_a_clip_of_another_model_is_cut_to_the_frame_of_the_one_that_changes_it(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    """ST-50: a clip of 768x1344 is priced as it is, then sent at 720x1280."""
    media = MediaTools(ASSETS.media)
    async with lab_for(db, object_store, temporal_client, migrated_url) as lab:
        with tempfile.TemporaryDirectory() as tmp:
            path = await media.color_clip(Path(tmp) / "c.mp4", width=768, height=1344, duration_s=5)
            data = path.read_bytes()
        async with db.session() as s:
            assets = AssetService(s, object_store, ASSETS, presign_ttl_s=600, media=media)
            clip = (await assets.put(data, mime="video/mp4")).asset
        edit = GenerationSpec(
            media="video",
            operator="edit",
            backend_id="fake.video",
            instruction="Make the scarf red.",
            source_asset_id=clip.id,
        )
        gid = await lab.launch(edit)
        assert await lab.run(gid) == "completed"
        gen = await lab.generation(gid)
        assert gen.request is not None and gen.spec["source_asset_id"] == str(clip.id)
        async with db.session() as s:
            a = models.Asset
            [cut] = await s.scalars(select(a).where(a.meta["cut_from"].astext == str(clip.id)))
        assert (cut.width, cut.height, float(cut.fps or 0)) == (720, 1280, 24.0)
        assert cut.duration_ms is not None and abs(cut.duration_ms - 5000) <= 60
        sent = json.dumps(gen.request)
        assert cut.storage_key in sent and clip.storage_key not in sent


# ------------------------------------------------------------------ failures
async def test_a_content_policy_refusal_fails_readably_and_is_never_retried(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    image = FakeImageBackend(
        CAPS.get("fake.image"),
        cost_usd_per_image=0.04,
        failures=FakeFailures(script=[ErrorCode.CONTENT_POLICY]),
    )
    video = FakeVideoBackend(
        CAPS.get("fake.video"), failures=FakeFailures(script=[ErrorCode.CONTENT_POLICY])
    )
    async with lab_for(db, object_store, temporal_client, migrated_url, image, video) as lab:
        gid = await lab.launch(image_spec(2))
        assert await lab.run(gid) == "failed"
        gen = await lab.generation(gid)
        assert gen.status == "failed" and len(image.calls) == 1  # one call, no retry
        assert gen.error == {
            "code": "content_policy",
            "message": "fake failure: generate (content_policy)",
            "retryable": False,
            "title": "Le fournisseur a refusé le contenu demandé.",  # explained (ST-10)
            "hint": explain("content_policy").hint,  # type: ignore[union-attr]
        }
        assert gen.request_hash is not None and gen.cost_usd == 0
        assert await lab.outputs(gid) == []
        assert [k for k, _, _ in await lab.ledger(gid)] == ["reservation", "release"]

        # Refused once the job ran: polled to the end, failed, nothing billed.
        vid = await lab.launch(video_spec(4))
        assert await lab.run(vid) == "failed"
        gen = await lab.generation(vid)
        assert gen.error is not None and gen.error["code"] == "content_policy"
        assert len(video.submitted) == 1 and gen.provider_job_id is not None
        assert [k for k, _, _ in await lab.ledger(vid)] == ["reservation", "release"]
        await settle_events()
        failed = [
            e
            for e in lab.drain()
            if e.type == "generation.updated" and e.data["status"] == "failed"
        ]
        assert failed and failed[0].data["reason"].startswith("Le fournisseur a refusé le contenu")


async def test_a_cancel_before_submission_releases_the_reservation(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    video = FakeVideoBackend(CAPS.get("fake.video"), cost_usd_per_s=0.05)
    async with lab_for(db, object_store, temporal_client, migrated_url, video) as lab:
        gid = await lab.launch(video_spec(6))
        assert await lab.run(gid, cancel_first=True) == "cancelled"
        gen = await lab.generation(gid)
        assert (gen.status, gen.provider_job_id, gen.error) == ("cancelled", None, None)
        assert video.submitted == []  # nothing reached the provider
        assert await lab.ledger(gid) == [
            ("reservation", "lab", Decimal("0.3")),
            ("release", "lab", Decimal("0.3")),
        ]
        assert await lab.deps.guard.lab_spend() == 0


async def test_a_failing_submit_leaves_the_request_and_its_hash(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    refused = FakeVideoBackend(
        CAPS.get("fake.video"), fail_at="submit", failures=FakeFailures(script=[ErrorCode.INVALID])
    )
    async with lab_for(db, object_store, temporal_client, migrated_url, refused) as lab:
        gid = await lab.launch(video_spec(4))
        assert await lab.run(gid) == "failed"
        gen = await lab.generation(gid)
        assert gen.request is not None and gen.request_hash == request_hash(gen.request)
        assert (gen.provider_job_id, gen.attempts) == (None, 1)
        assert gen.error is not None and gen.error["code"] == "invalid"
        assert [k for k, _, _ in await lab.ledger(gid)] == ["reservation", "release"]

    # An overloaded provider is tried again, with the same request.
    flaky = FakeVideoBackend(
        CAPS.get("fake.video"),
        fail_at="submit",
        failures=FakeFailures(script=[ErrorCode.OVERLOADED, None]),
    )
    async with lab_for(db, object_store, temporal_client, migrated_url, flaky) as lab:
        gid = await lab.launch(video_spec(4))
        assert await lab.run(gid) == "completed"
        gen = await lab.generation(gid)
        assert gen.attempts == 2 and len(flaky.submitted) == 1
        assert flaky.submitted[0].request_hash == gen.request_hash


async def test_a_lab_cap_too_low_blocks_before_any_call(
    db: Database, object_store: ObjectStore, temporal_client: Client, migrated_url: str
) -> None:
    image = FakeImageBackend(CAPS.get("fake.image"), cost_usd_per_image=0.4)
    tight = BudgetConfig(
        daily_cap_usd=Decimal(100), lab_daily_cap_usd=Decimal("0.5"), llm_tokens_per_episode=1
    )
    async with lab_for(db, object_store, temporal_client, migrated_url, image, budget=tight) as lab:
        gid = await lab.launch(image_spec(2))
        assert await lab.run(gid) == "budget_blocked"
        gen = await lab.generation(gid)
        assert gen.status == "budget_blocked" and image.calls == []
        assert gen.error is not None and gen.error["code"] == "budget_exceeded"
        assert gen.request_hash is not None  # written before the reservation was refused
        assert await lab.ledger(gid) == []
