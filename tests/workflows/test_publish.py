"""D-06: a post on a real Temporal server: its hour, its cancellation, a worker that dies half-way
and another that starts, and never the same post twice."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.worker import Worker

from services.worker.activities.distribution import DistributionActivities
from services.worker.calendar import resume_publications
from services.worker.workflows.publish import PublishWorkflow
from studio_core.assets import ObjectStore
from studio_core.config import WorkflowsConfig, load_workflows_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.distribution.base import Network
from studio_core.distribution.fake import FakePublisher
from studio_core.distribution.sending import Sending
from studio_core.lab.launcher import TemporalLauncher
from studio_core.lab.orchestration import publish_workflow_id
from tests.integration.conftest import make_settings
from tests.posting import ME, Post, ready

pytestmark = pytest.mark.integration
FILE = load_workflows_config(Path(__file__).resolve().parents[2] / "config")
CONFIG: WorkflowsConfig = FILE.model_copy(
    update={
        "retry": FILE.retry.model_copy(update={"initial_interval_s": 0.05, "max_interval_s": 0.1})
    }
)


@pytest.fixture
async def post(db: Database, migrated_url: str, object_store: ObjectStore, tmp_path: Path) -> Post:
    return await ready(db, migrated_url, object_store, tmp_path)


class Line:
    """The launcher of the API and a worker, on a queue of their own."""

    def __init__(self, client: Client, post: Post) -> None:
        self.client, self.post = client, post
        self.queue = f"publish-{uuid.uuid4().hex}"

        async def connected() -> Client:
            return client

        self.launcher = TemporalLauncher(connected, task_queue=self.queue, config=CONFIG)

    @asynccontextmanager
    async def worker(self) -> AsyncIterator[None]:
        async with Worker(
            self.client,
            task_queue=self.queue,
            workflows=[PublishWorkflow],
            activities=DistributionActivities(self.post.deps).all(),
        ):
            yield

    async def wake(self, *networks: Network) -> None:
        for network in networks:
            await self.launcher.wake_publication(self.post.cards[network])

    async def until(self, network: Network, *states: str) -> models.Publication:
        return await self.when(network, lambda row: row.state in states)

    async def when(
        self, network: Network, right: Callable[[models.Publication], bool]
    ) -> models.Publication:
        for _ in range(400):
            if right(row := await self.post.row(network)):
                return row
            await asyncio.sleep(0.05)
        raise AssertionError(f"{network} stays {row.state}: {row.problem}")

    async def over(self, network: Network) -> None:
        handle = self.client.get_workflow_handle(publish_workflow_id(self.post.cards[network]))
        async with asyncio.timeout(20):
            await handle.result()
        assert (await handle.describe()).status == WorkflowExecutionStatus.COMPLETED


@pytest.fixture
def line(temporal_client: Client, post: Post) -> Line:
    return Line(temporal_client, post)


async def test_five_networks_one_of_them_failing(line: Line, post: Post) -> None:
    everywhere: tuple[Network, ...] = ("tiktok", "instagram", "youtube", "facebook", "x")
    post.world.next("facebook", "refused_later")
    await post.confirm(*everywhere)
    async with line.worker():
        await line.wake(*everywhere, *everywhere)  # a double click
        for network in everywhere:
            await line.until(network, "published", "failed")
            await line.over(network)
        assert (await post.row("facebook")).state == "failed"
        async with post.deps.db.session() as s:
            await post.publications.retry(s, post.cards["facebook"], actor=ME)
        await line.wake("facebook")
        await line.until("facebook", "published")
    assert {n: len(post.world.of(n)) for n in everywhere} == {
        **dict.fromkeys(everywhere, 1),
        "facebook": 2,
    }


async def test_it_leaves_at_its_hour(line: Line, post: Post) -> None:
    hour = datetime.now(UTC) + timedelta(seconds=2)
    await post.edit("x", due_at=hour)
    await post.confirm("x")
    async with line.worker():
        await line.wake("x")
        await asyncio.sleep(0.7)
        assert (await post.row("x")).state == "scheduled" and post.world.of("x") == []
        row = await line.until("x", "published")
    assert row.sent_at is not None and row.sent_at >= hour


async def test_cancelled_then_confirmed_at_another_hour(line: Line, post: Post) -> None:
    await post.edit("x", due_at=datetime.now(UTC) + timedelta(hours=3))
    await post.confirm("x")
    async with line.worker():
        await line.wake("x")
        await post.publications.cancel(post.cards["x"], actor=ME)
        await line.wake("x")
        await line.over("x")
        assert post.world.of("x") == []
        await post.edit("x", due_at=None)
        await post.confirm("x")
        await line.wake("x")
        await line.until("x", "published")
    assert len(post.world.of("x")) == 1


async def test_a_worker_that_dies_once_the_post_left(
    line: Line, post: Post, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan's own test: the network took it, the worker is gone before it is written."""
    died = 0
    arrived = Sending._arrived

    async def dies_once(self: Sending, *args: object) -> None:
        nonlocal died
        died += 1
        if died == 1:
            raise RuntimeError("killed")
        await arrived(self, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(Sending, "_arrived", dies_once)
    await post.confirm("tiktok")  # Buffer: no key against duplicates
    async with line.worker():
        await line.wake("tiktok")
        await line.until("tiktok", "published")
    assert died == 2 and len(post.world.of("tiktok")) == 1


async def test_another_worker_takes_the_calendar_up(line: Line, post: Post) -> None:
    """Nobody was woken: the worker reads what waits when it starts."""
    await post.confirm("x", "youtube")
    settings = make_settings(
        str(post.deps.db.engine.url.render_as_string(hide_password=False)),
        temporal_task_queue=line.queue,
    )
    assert await resume_publications(line.client, settings, post.deps.db) == 2
    async with line.worker():
        await line.until("x", "published")
        await line.until("youtube", "published")
        await line.over("x")
        await line.over("youtube")
    assert await resume_publications(line.client, settings, post.deps.db) == 0


async def test_what_never_works_is_said(
    line: Line, post: Post, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: object, **__: object) -> None:
        raise RuntimeError("a bug")

    monkeypatch.setattr(FakePublisher, "submit", broken)
    await post.confirm("x")
    async with line.worker():
        await line.wake("x")
        row = await line.until("x", "failed", "attention")
        await line.over("x")
    assert (row.state, (row.problem or {})["error"]) == ("failed", "studio")
