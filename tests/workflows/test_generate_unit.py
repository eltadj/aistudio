"""M5-02: GenerateUnitWorkflow on a real Temporal server, with fake back ends.

A take follows its generation; a passing failure is asked again on the same take; a content
policy refusal stops at once; the clip is in our store and its cost on the episode's budget.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from temporalio.client import Client

from services.worker.main import build_worker, studio_deps
from studio_core.buildgraph import BuildGraph, last_frame_node
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.ir.generation import RefRole
from studio_core.ir.shot import ShotIR
from studio_core.lab.backends import BackendPool
from studio_core.lab.orchestration import (
    CANCEL_SIGNAL,
    GENERATE_UNIT_WORKFLOW,
    GenerateUnitInput,
    generate_unit_workflow_id,
)
from studio_core.providers.base import ErrorCode
from studio_core.providers.fake import FakeFailures, FakeVideoBackend
from studio_core.realtime import RealtimeHub, StreamEvent
from tests.conftest import make_settings
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import Studio
from tests.integration.test_episode_compiler import studio as studio
from tests.workflows.test_lab_api_temporal import CAPS, FAST

pytestmark = pytest.mark.integration


@dataclass
class Stage:
    studio: Studio
    deps: StudioDeps
    client: Client
    queue: str
    video: FakeVideoBackend

    async def launched(self, *shots: ShotIR) -> list[models.GenerationUnit]:
        """An episode of these shots, its clips launched by a person: the ones that carry on
        from another wait for it."""
        episode = await self.studio.episode(14, list(shots))
        async with self.studio.db.session() as s:
            units = await self.deps.compiler(s).compile(episode)
            for unit in units:
                if unit.unit.previous_unit_id is None:
                    await self.deps.takes(s).open(unit, created_by="creator@example.com")
                else:
                    unit.row.launched_key = unit.row.cache_key
            return [u.row for u in units]

    async def run(self, unit_id: uuid.UUID, *, cancel_first: bool = False) -> str:
        handle = await self.client.start_workflow(
            GENERATE_UNIT_WORKFLOW,
            GenerateUnitInput.of(unit_id, FAST),
            id=generate_unit_workflow_id(unit_id),
            task_queue=self.queue,
            start_signal=CANCEL_SIGNAL if cancel_first else None,
        )
        result: str = await asyncio.wait_for(handle.result(), 60)
        return result

    async def takes(self, unit_id: uuid.UUID) -> list[tuple[models.Take, models.Generation]]:
        """Its takes, first to last."""
        t, g = models.Take, models.Generation
        async with self.studio.db.session() as s:
            rows = await s.execute(
                select(t, g)
                .join(g, g.id == t.generation_id)
                .where(t.unit_id == unit_id)
                .order_by(t.created_at)
            )
            return [(row[0], row[1]) for row in rows]

    async def unit(self, unit_id: uuid.UUID) -> models.GenerationUnit:
        async with self.studio.db.session() as s:
            return await s.get_one(models.GenerationUnit, unit_id)


@asynccontextmanager
async def stage_for(
    studio: Studio, client: Client, url: str, failures: FakeFailures | None = None
) -> AsyncIterator[Stage]:
    video = FakeVideoBackend(CAPS.get("fake.video"), cost_usd_per_s=0.05, failures=failures)
    deps = studio_deps(make_settings(url), studio.db, studio.store)
    deps.backends = BackendPool(CAPS, include_fakes=True, adapters={"fake.video": video})
    queue = f"test-unit-{uuid.uuid4().hex[:8]}"
    async with build_worker(client, queue, deps):
        yield Stage(studio, deps, client, queue, video)


async def test_a_take_follows_its_clip_to_the_store_and_the_budget(
    studio: Studio, temporal_client: Client, migrated_url: str
) -> None:
    hub = RealtimeHub(migrated_url)
    seen: list[StreamEvent] = []
    try:
        async with (
            hub.subscribe(studio.universe_id) as events,
            stage_for(studio, temporal_client, migrated_url) as stage,
        ):
            [unit] = await stage.launched(studio.shot(1, "mira"))
            assert await stage.run(unit.id) == "needs_review"
            await asyncio.sleep(0.3)  # NOTIFY travels after each commit
            while not events.empty():
                seen.append(events.get_nowait())
            [(take, generation)] = await stage.takes(unit.id)
            again = await stage.run(unit.id)  # started twice: nothing more to do
            assert (again, len(await stage.takes(unit.id))) == ("needs_review", 1)
    finally:
        await hub.stop()
    assert (take.status, take.operator, take.cache_key) == (
        "needs_review",
        "generate",
        unit.cache_key,
    )
    assert (generation.status, generation.exploration_id) == ("completed", None)
    assert generation.request_hash is not None
    moved = [e.data["status"] for e in seen if e.type == "take.updated"]
    assert moved == ["submitted", "stored", "perceiving", "needs_review"]
    cards = [e.data for e in seen if e.type == "generation.updated"]
    assert {c["label"] for c in cards} == {"Vidéo · Épisode 14, clip A"}
    assert {c["workflow_id"] for c in cards} == {f"episode-{unit.episode_id}"}

    async with studio.db.session() as s:
        o, a, e = models.GenerationOutput, models.Asset, models.CostLedgerEntry
        clip = await s.scalar(
            select(a).join(o, o.asset_id == a.id).where(o.generation_id == generation.id)
        )
        assert clip is not None and clip.kind == "video"
        data = await studio.store.get_bytes(clip.storage_key)
        assert hashlib.sha256(data).hexdigest() == clip.sha256  # copied to our store
        frame = last_frame_node(clip.sha256).key
        kept = await BuildGraph(s).lookup([frame])
        image = await s.get_one(a, kept[frame])
        assert (image.width, image.height) == (clip.width, clip.height)
        rows = await s.execute(
            select(e.kind, e.scope, e.usd, e.episode_id, e.take_id)
            .where(e.generation_id == generation.id)
            .order_by(e.created_at)
        )
        cost = Decimal("0.05") * unit.unit_ir["duration_s"]
        assert [tuple(r) for r in rows] == [
            ("reservation", "episode", cost, unit.episode_id, take.id),
            ("settlement", "episode", cost, unit.episode_id, take.id),
        ]
        episode = await s.get_one(models.Episode, unit.episode_id)
        assert (episode.spent_usd, episode.reserved_usd) == (cost, Decimal(0))
        shot = await s.scalar(select(models.Shot).where(models.Shot.episode_id == episode.id))
        assert shot is not None and shot.status == "needs_review"


async def test_a_passing_failure_is_asked_again_on_the_same_take(
    studio: Studio, temporal_client: Client, migrated_url: str
) -> None:
    failures = FakeFailures(script=[ErrorCode.OVERLOADED, None], retryable=True)
    async with stage_for(studio, temporal_client, migrated_url, failures) as stage:
        [unit] = await stage.launched(studio.shot(1, "mira"))
        assert await stage.run(unit.id) == "needs_review"
        [(take, generation)] = await stage.takes(unit.id)
        assert (take.status, generation.status) == ("needs_review", "completed")
        assert (generation.attempts, generation.error) == (2, None)
        assert len(stage.video.submitted) == 2


async def test_a_refused_content_stops_at_once_and_is_not_paid_again(
    studio: Studio, temporal_client: Client, migrated_url: str
) -> None:
    failures = FakeFailures(script=[ErrorCode.CONTENT_POLICY], retryable=True)
    async with stage_for(studio, temporal_client, migrated_url, failures) as stage:
        [unit] = await stage.launched(studio.shot(1, "mira"))
        assert await stage.run(unit.id) == "abandoned"
        [(take, generation)] = await stage.takes(unit.id)
        assert (take.status, generation.status, generation.attempts) == ("abandoned", "failed", 1)
        assert generation.error is not None and generation.error["code"] == "content_policy"
        after = await stage.unit(unit.id)
        assert (after.status, after.launched_key) == ("failed", "")
        # The workflow started again does not launch by itself what a person has to look at.
        assert await stage.run(unit.id) == "abandoned"
        assert len(stage.video.submitted) == 1


async def test_a_clip_that_carries_on_waits_for_the_last_image_of_the_one_before(
    studio: Studio, temporal_client: Client, migrated_url: str
) -> None:
    async with stage_for(studio, temporal_client, migrated_url) as stage:
        shots = [
            studio.shot(1, "mira", duration_s=16.0),
            studio.shot(2, "mira", duration_s=16.0, continuous_with_previous=True),
        ]
        first, second = await stage.launched(*shots)
        assert second.unit_ir["previous_unit_id"] == first.key
        assert await stage.run(first.id) == "needs_review"
        [(take, _)] = await stage.takes(first.id)
        async with studio.db.session() as s:
            await stage.deps.takes(s).choose(take.id, reviewer="creator@example.com")
        waiting = await stage.unit(second.id)
        assert waiting.cache_key != second.cache_key  # it has the last image now
        assert waiting.launched_key == waiting.cache_key  # and stays launched
        assert await stage.run(second.id) == "needs_review"
        [(_, generation)] = await stage.takes(second.id)
        roles = [r["item"]["role"] for r in generation.spec["references"]]
        assert RefRole.CONTINUITY.value in roles
        chosen = await stage.unit(first.id)
        assert chosen.status == "approved"
        async with studio.db.session() as s:
            approved = await s.scalar(
                select(func.count())
                .select_from(models.Shot)
                .where(models.Shot.approved_take_id == take.id, models.Shot.status == "approved")
            )
            assert approved == 1


async def test_cancelled_before_it_is_asked_for_nothing_is_paid(
    studio: Studio, temporal_client: Client, migrated_url: str
) -> None:
    async with stage_for(studio, temporal_client, migrated_url) as stage:
        [unit] = await stage.launched(studio.shot(1, "mira"))
        assert await stage.run(unit.id, cancel_first=True) == "cancelled"
        [(take, generation)] = await stage.takes(unit.id)
        assert take.status == "abandoned"
        assert generation.status == "cancelled"
        assert stage.video.submitted == []
        assert (await stage.unit(unit.id)).launched_key == ""


async def test_a_person_refuses_then_keeps_an_earlier_take(
    studio: Studio, temporal_client: Client, migrated_url: str
) -> None:
    async with stage_for(studio, temporal_client, migrated_url) as stage:
        [unit] = await stage.launched(studio.shot(1, "mira"))
        await stage.run(unit.id)
        async with studio.db.session() as s:
            compiled = await stage.deps.compiler(s).compile_unit(unit.id)
            await stage.deps.takes(s).open(compiled, created_by="creator@example.com")
        await stage.run(unit.id)
        (first, _), (second, _) = await stage.takes(unit.id)
        async with studio.db.session() as s:
            takes = stage.deps.takes(s)
            await takes.choose(second.id, reviewer="creator@example.com")
        async with studio.db.session() as s:
            takes = stage.deps.takes(s)
            assert (await takes.get(first.id)).status == "superseded"
            await takes.refuse(second.id, reviewer="creator@example.com", reasons=["raccord"])
        assert (await stage.unit(unit.id)).status == "pending"
        async with studio.db.session() as s:
            assert await BuildGraph(s).lookup([unit.cache_key]) == {}
            await stage.deps.takes(s).choose(first.id, reviewer="creator@example.com")
        async with studio.db.session() as s:
            assert unit.cache_key in await BuildGraph(s).lookup([unit.cache_key])
            verdicts = await s.scalars(
                select(models.Review.verdict)
                .where(models.Review.item_id.in_([first.id, second.id]))
                .order_by(models.Review.created_at)
            )
            assert list(verdicts) == ["accept", "reject", "accept"]
