"""An episode ready to be sent, its accounts connected, and the worker's steps by hand."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update

from services.worker.main import studio_deps
from studio_core.assets import ObjectStore
from studio_core.config import DistributionConfig, load_distribution_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.deps import StudioDeps
from studio_core.distribution.base import Network
from studio_core.distribution.fake import FakeNetworks
from studio_core.distribution.publications import Card, Changes, Publications
from studio_core.distribution.publishers import Publishers
from studio_core.lab.orchestration import PublishStep
from tests.conftest import ROOT
from tests.integration.conftest import make_settings
from tests.released import released

ME = "creator@example.com"
LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


def quick(**changes: Any) -> DistributionConfig:
    """The delivery of the studio, without its waits."""
    config = load_distribution_config(ROOT / "config")
    fast = {"retry_s": 0, "first_look_s": 0, "slowest_look_s": 0.05, **changes}
    return config.model_copy(update={"delivery": config.delivery.model_copy(update=fast)})


@dataclass
class Post:
    """A studio whose episode is published, and the networks it goes to."""

    deps: StudioDeps
    world: FakeNetworks
    episode: uuid.UUID
    cards: dict[Network, uuid.UUID] = field(default_factory=dict)

    @property
    def publications(self) -> Publications:
        return self.deps.publications()

    async def all(self) -> dict[Network, Card]:
        async with self.deps.db.session() as s:
            return {c.post.network: c for c in await self.publications.of_episode(s, self.episode)}

    async def row(self, network: Network) -> models.Publication:
        async with self.deps.db.session() as s:
            return await s.get_one(models.Publication, self.cards[network])

    async def edit(self, network: Network, **changes: Any) -> None:
        async with self.deps.db.session() as s:
            await self.publications.edit(s, self.cards[network], Changes(**changes), actor=ME)

    async def put(self, network: Network, **values: Any) -> None:
        """What time, or a crash, would have written."""
        p = models.Publication
        async with self.deps.db.session() as s:
            await s.execute(update(p).where(p.id == self.cards[network]).values(**values))

    async def confirm(self, *networks: Network) -> None:
        cards = await self.all()
        shown = {self.cards[n]: cards[n].fingerprint for n in networks}
        async with self.deps.db.session() as s:
            await self.publications.confirm(s, self.episode, shown, actor=ME)

    async def next(self, network: Network) -> PublishStep:
        return await self.deps.sending().next(self.cards[network])

    async def send(self, network: Network) -> str:
        await self.deps.sending().send(self.cards[network])
        return (await self.row(network)).state

    async def go(self, network: Network, *, most: int = 20) -> models.Publication:
        """The worker, until it has nothing left to do."""
        sending = self.deps.sending()
        for _ in range(most):
            step = await self.next(network)
            if step.do == "end":
                return await self.row(network)
            assert step.wait_s < 1, f"{network} waits {step.wait_s} s"
            await (sending.send if step.do == "send" else sending.look)(self.cards[network])
        raise AssertionError(f"{network} never ends: {(await self.row(network)).state}")

    async def journal(self, network: Network, kind: str) -> list[dict[str, Any]]:
        e = models.PublicationEvent
        async with self.deps.db.session() as s:
            rows = await s.scalars(
                select(e.data)
                .where(e.publication_id == self.cards[network], e.kind == kind)
                .order_by(e.id)
            )
            return list(rows)

    async def count(self) -> int:
        async with self.deps.db.session() as s:
            return await s.scalar(select(func.count()).select_from(models.Publication)) or 0


async def ready(
    db: Database,
    url: str,
    store: ObjectStore,
    tmp: Path,
    *,
    config: DistributionConfig | None = None,
    prepared: bool = True,
) -> Post:
    """The cards of the five networks, each ready to be confirmed."""
    world = FakeNetworks.demo()
    publishers = Publishers(config or quick(), fakes=world)
    deps = studio_deps(make_settings(url), db, store, publishers=publishers)
    post = Post(deps, world, await released(deps, tmp))
    await deps.accounts().check()
    if prepared:
        async with db.session() as s:
            await deps.publications().prepare(s, post.episode, actor=ME)
        post.cards = {n: c.row.id for n, c in (await post.all()).items()}
        await post.edit("youtube", made_for_kids=False)
    return post


def ago(**delta: float) -> datetime:
    return datetime.now(UTC) - timedelta(**delta)
