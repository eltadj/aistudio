"""The networks, played (D-01): what tests, the browser suite and a laptop without a key publish
on. Nothing leaves the process.

`FakeNetworks` is the world: the accounts and the posts of every network, which outlives the
`FakePublisher` of one task, as the real ones do. What goes wrong is decided beforehand, by a test
(`world.next("youtube", "lost_answer")`) or, in a browser, by a word in the text of the post:

    [refus]     the network refuses it once, once it has taken it
    [accès]     the account is no longer accepted, until it is checked again
    [quota]     no more posts for now, once
    [coupure]   the answer never comes, though the post left
    [perdu]     the answer never comes, and the post did not leave
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal

from studio_core.config import DistributionConfig
from studio_core.distribution.base import (
    Account,
    Exchange,
    Leaving,
    MediaSource,
    Network,
    Outcome,
    Post,
    Quota,
    Refusal,
    Submission,
)
from studio_core.distribution.rules import refusals, served_by
from studio_core.errors import (
    AccessLost,
    DeliveryRefused,
    DeliveryUnavailable,
    DeliveryUncertain,
    QuotaReached,
)

Trouble = Literal["refused_later", "refused", "access", "quota", "down", "lost_answer", "lost"]
MARKS: dict[str, Trouble] = {
    "[refus]": "refused_later",
    "[accès]": "access",
    "[quota]": "quota",
    "[coupure]": "lost_answer",
    "[perdu]": "lost",
}
NAMES: dict[Network, str] = {
    "tiktok": "@studio.demo",
    "instagram": "@studio.demo",
    "youtube": "Studio Démo",
    "facebook": "Studio Démo (Page)",
    "x": "@studiodemo",
}


@dataclass
class Sent:
    """A post on its network."""

    ref: str
    key: str
    post: Post
    media: MediaSource
    video_sha256: str
    at: datetime
    looks: int = 0
    outcome: Outcome | None = None  # decided beforehand; None: it goes well
    taken_back: bool = False


@dataclass
class FakeNetworks:
    accounts: dict[Network, Account] = field(default_factory=dict)
    posts: dict[str, Sent] = field(default_factory=dict)
    ready_after: int = 1  # how many looks before the network has done with it
    quota: Quota = field(default_factory=lambda: Quota(left=2950, limit=3000, days=30))
    _next: dict[Network, list[Trouble]] = field(default_factory=lambda: defaultdict(list))
    _seen: set[str] = field(default_factory=set)

    @classmethod
    def demo(cls) -> FakeNetworks:
        """One connected account per network."""
        return cls(
            {
                network: Account(
                    network=network,
                    external_id=f"fake-{network}",
                    name=name,
                    url=f"https://{network}.example/studio-demo",
                )
                for network, name in NAMES.items()
            }
        )

    def next(self, network: Network, *troubles: Trouble) -> None:
        """What happens to the next posts of a network, in order."""
        self._next[network] += troubles

    def set_state(self, network: Network, state: Literal["connected", "reconnect"]) -> None:
        self.accounts[network] = self.accounts[network].model_copy(update={"state": state})

    def of(self, network: Network) -> list[Sent]:
        return [s for s in self.posts.values() if s.post.network == network]

    def trouble(self, post: Post, key: str) -> Trouble | None:
        if self._next[post.network]:
            return self._next[post.network].pop(0)
        for mark, trouble in MARKS.items():
            # Once per sending: the same key asked again, or the next try, goes well.
            seen = f"{mark}:{post.account}:{post.file.sha256}"
            if mark in post.text and seen not in self._seen:
                self._seen.add(seen)
                return trouble
        return None


class FakePublisher:
    """Implements `Publisher` on a `FakeNetworks`."""

    def __init__(self, provider: str, config: DistributionConfig, world: FakeNetworks) -> None:
        self.provider = provider
        self.config = config
        self.world = world
        self.exchanges: list[Exchange] = []

    def _said(self, asked: str, status: int | None, **answer: object) -> None:
        self.world.quota = self.world.quota.model_copy(
            update={"left": max(self.world.quota.left - 1, 0)}
        )
        self.exchanges.append(Exchange(asked, status, {}, answer, quota=self.world.quota))

    def check(self, post: Post, account: Account) -> list[Refusal]:
        return refusals(post, account, self.config)

    async def accounts(self) -> list[Account]:
        mine: Sequence[Network] = served_by(self.config, self.provider)
        found = [a for n, a in self.world.accounts.items() if n in mine]
        self._said("accounts", 200, count=len(found))
        return found

    @property
    def keyed(self) -> bool:
        return self.provider != "buffer"  # as the services themselves

    async def submit(
        self, post: Post, media: MediaSource, key: str, leaving: Leaving | None = None
    ) -> Submission:
        known = next((s for s in self.world.posts.values() if s.key == key), None)
        if known is not None:  # the same sending asked twice: a service with keys answers this
            return Submission(ref=known.ref, at=known.at)
        account = self.world.accounts.get(post.network)
        if account is None or account.external_id != post.account or account.state != "connected":
            self._said("submit", 401)
            raise AccessLost("The account is not connected any more")
        trouble = self.world.trouble(post, key)
        if trouble == "access":
            self.world.set_state(post.network, "reconnect")
            self._said("submit", 401)
            raise AccessLost("The account is not connected any more")
        if trouble == "quota":
            self._said("submit", 429)
            raise QuotaReached("Too many posts today", retry_after_s=3600)
        if trouble != "down" and leaving is not None:
            await leaving()
        if trouble == "refused":
            self._said("submit", 422)
            raise DeliveryRefused("The network refused the file")
        if trouble == "down":
            self._said("submit", 503)
            raise DeliveryUnavailable("The service is down")
        if trouble == "lost":
            self._said("submit", None)
            raise DeliveryUncertain("No answer in time")
        data = media.video.read_bytes()
        ref = f"fake-{post.network}-{len(self.world.posts) + 1}"
        sent = Sent(ref, key, post, media, hashlib.sha256(data).hexdigest(), datetime.now(UTC))
        if trouble == "refused_later":
            sent.outcome = Outcome(
                state="failed", error="refused", said="The video could not be processed"
            )
        self.world.posts[ref] = sent
        if trouble == "lost_answer":
            self._said("submit", None)
            raise DeliveryUncertain("No answer in time")
        self._said("submit", 202, id=ref)
        return Submission(ref=ref, at=sent.at)

    async def find(
        self, key: str, post: Post, since: datetime, known: Collection[str] = ()
    ) -> Submission | None:
        mine = [s for r, s in self.world.posts.items() if r not in known and s.at >= since]
        found = next((s for s in mine if s.key == key), None)
        self._said("find", 200, found=found is not None)
        return Submission(ref=found.ref, at=found.at) if found else None

    async def status(self, ref: str) -> Outcome:
        sent = self.world.posts[ref]
        sent.looks += 1
        if sent.taken_back:
            outcome = Outcome(state="cancelled")
        elif sent.looks <= self.world.ready_after:
            outcome = Outcome(state="processing")
        elif sent.outcome is not None:
            outcome = sent.outcome
        else:
            draft = sent.post.visibility == "draft"
            outcome = Outcome(
                state="published",
                url=None if draft else f"https://{sent.post.network}.example/p/{ref}",
                at=datetime.now(UTC),
            )
        self._said("status", 200, state=outcome.state)
        return outcome

    async def cancel(self, ref: str) -> bool:
        sent = self.world.posts[ref]
        gone = sent.looks > self.world.ready_after
        if not gone:
            self.world.posts[ref] = replace(sent, taken_back=True)
        self._said("cancel", 200, cancelled=not gone)
        return not gone
