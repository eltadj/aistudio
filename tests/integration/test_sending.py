"""D-06: one try after another, without Temporal: what leaves, once, and what is said of it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from studio_core.assets import ObjectStore
from studio_core.db.session import Database
from studio_core.distribution.base import Network
from studio_core.errors import InvalidStateTransition
from tests.posting import ME, Post, ago, quick, ready

pytestmark = pytest.mark.integration
ALL: tuple[Network, ...] = ("tiktok", "instagram", "youtube", "facebook", "x")


@pytest.fixture
async def post(db: Database, migrated_url: str, object_store: ObjectStore, tmp_path: Path) -> Post:
    return await ready(db, migrated_url, object_store, tmp_path)


async def test_the_exact_file_goes_everywhere_once(post: Post) -> None:
    await post.edit("youtube", thumbnail_at_s=1.0, visibility="private")
    await post.confirm(*ALL)
    cards = await post.all()
    for network in ALL:
        row = await post.go(network)
        assert (row.state, row.problem) == ("published", None)
        assert row.url and row.published_at and row.external_ref
        (sent,) = post.world.of(network)
        assert sent.video_sha256 == row.file_sha256 and sent.key == row.key
        assert sent.post == cards[network].post
    youtube = post.world.of("youtube")[0]
    assert youtube.post.visibility == "private" and youtube.media.thumbnail is not None
    asked = [e["asked"] for e in await post.journal("youtube", "exchange")]
    assert asked[:2] == ["accounts", "submit"] and set(asked[2:]) == {"status"}


async def test_one_refuses_and_the_others_do_not_mind(post: Post) -> None:
    post.world.next("instagram", "refused_later")
    await post.confirm(*ALL)
    states = {n: (await post.go(n)).state for n in ALL}
    assert states == {**dict.fromkeys(ALL, "published"), "instagram": "failed"}
    failed = await post.row("instagram")
    assert failed.problem == {"error": "refused", "said": "The video could not be processed"}
    # Sent again, it alone, under another key.
    async with post.deps.db.session() as s:
        await post.publications.retry(s, failed.id, actor=ME)
    assert (await post.go("instagram")).state == "published"
    assert [len(post.world.of(n)) for n in ALL] == [1, 2, 1, 1, 1]
    keys = {s.key for s in post.world.of("instagram")}
    assert keys == {f"studio-{failed.id.hex}-1", f"studio-{failed.id.hex}-2"}


async def test_an_access_lost_since_it_was_prepared(post: Post) -> None:
    await post.confirm("youtube")
    post.world.set_state("youtube", "reconnect")
    row = await post.go("youtube")
    assert (row.state, (row.problem or {})["error"]) == ("failed", "access")
    assert post.world.of("youtube") == []
    assert [r.code for r in (await post.all())["youtube"].refusals] == ["access"]
    # Connected again at the service: sent again without going through the page of the accounts.
    post.world.set_state("youtube", "connected")
    async with post.deps.db.session() as s:
        await post.publications.retry(s, row.id, actor=ME)
    assert (await post.go("youtube")).state == "published"
    assert (await post.all())["youtube"].refusals == []


async def test_the_access_refused_with_the_post(post: Post) -> None:
    post.world.next("x", "access")
    await post.confirm("x")
    assert ((await post.go("x")).problem or {})["error"] == "access"
    assert (await post.all())["x"].account.state == "reconnect"


async def test_a_quota_waits_as_long_as_it_must(post: Post) -> None:
    post.world.next("tiktok", "quota")
    await post.confirm("tiktok")
    assert await post.send("tiktok") == "scheduled"
    row = await post.row("tiktok")
    assert row.problem and (row.problem["error"], row.problem["tries"]) == ("quota", 1)
    step = await post.next("tiktok")
    assert step.do == "send" and 3500 < step.wait_s <= 3600
    assert await post.send("tiktok") == "scheduled"  # too early: nothing is asked
    await post.put("tiktok", problem={**row.problem, "again_at": ago(seconds=1).isoformat()})
    assert (await post.go("tiktok")).state == "published"


async def test_a_service_that_is_down_is_asked_again_then_left(post: Post) -> None:
    tries = post.deps.sending().delivery.tries
    post.world.next("x", *["down"] * (tries - 1))
    await post.confirm("x")
    assert (await post.go("x")).state == "published"
    post.world.next("tiktok", *["down"] * tries)
    await post.confirm("tiktok")
    row = await post.go("tiktok")
    assert (row.state, (row.problem or {})["error"]) == ("failed", "down")
    assert post.world.of("tiktok") == []


@pytest.mark.parametrize("network", ["tiktok", "youtube"])
async def test_no_answer_though_it_left(post: Post, network: Network) -> None:
    """The classic of double posts: it is found, and nothing is sent again."""
    post.world.next(network, "lost_answer")
    await post.confirm(network)
    assert await post.send(network) == "sending"
    assert ((await post.row(network)).problem or {})["error"] == "uncertain"
    row = await post.go(network)
    assert (row.state, row.problem) == ("published", None)
    assert len(post.world.of(network)) == 1


async def test_no_answer_and_it_did_not_leave(post: Post) -> None:
    """A service that knows our keys is asked again; for the other, a person looks."""
    post.world.next("youtube", "lost")
    post.world.next("tiktok", "lost")
    await post.confirm("youtube", "tiktok")
    assert (await post.go("youtube")).state == "published"
    row = await post.go("tiktok")
    assert (row.state, (row.problem or {})["error"]) == ("attention", "uncertain")
    assert post.world.of("tiktok") == [] and len(post.world.of("youtube")) == 1
    async with post.deps.db.session() as s:
        await post.publications.resolve(s, row.id, online=False, actor=ME)
    assert (await post.go("tiktok")).state == "published"
    assert len(post.world.of("tiktok")) == 1


async def test_the_worker_stops_once_it_left(post: Post, monkeypatch: pytest.MonkeyPatch) -> None:
    """Killed between the answer and the database: the next worker finds the post."""
    from studio_core.distribution.sending import Sending

    async def killed(*_: object) -> None:
        raise RuntimeError("killed")

    await post.confirm("x")
    with monkeypatch.context() as m:
        m.setattr(Sending, "_arrived", killed)
        with pytest.raises(RuntimeError):
            await post.deps.sending().send(post.cards["x"])
    row = await post.row("x")
    assert (row.state, row.external_ref) == ("sending", None) and row.sent_at
    assert (await post.go("x")).state == "published"
    assert len(post.world.of("x")) == 1


async def test_the_worker_stops_before_it_leaves(post: Post) -> None:
    await post.confirm("x")
    await post.put("x", state="sending")  # the file was going up
    assert (await post.go("x")).state == "published"
    assert len(post.world.of("x")) == 1


async def test_taken_back_while_the_file_goes_up(
    post: Post, monkeypatch: pytest.MonkeyPatch
) -> None:
    from studio_core.distribution.fake import FakePublisher

    submit = FakePublisher.submit

    async def slow(self, asked, media, key, leaving=None):  # type: ignore[no-untyped-def]
        await post.publications.cancel(post.cards["x"], actor=ME)
        return await submit(self, asked, media, key, leaving)

    monkeypatch.setattr(FakePublisher, "submit", slow)
    await post.confirm("x")
    assert await post.send("x") == "draft"
    assert post.world.of("x") == []
    assert (await post.next("x")).do == "end"


async def test_taken_back_before_its_hour_and_at_the_service(post: Post) -> None:
    later = datetime.now(UTC) + timedelta(hours=5)
    await post.edit("x", due_at=later)
    await post.confirm("x", "tiktok", "facebook")
    step = await post.next("x")
    assert step.do == "send" and 17_900 < step.wait_s <= 18_000
    assert await post.send("x") == "scheduled"  # not before its hour, whoever asks
    await post.publications.cancel(post.cards["x"], actor=ME)
    row = await post.row("x")
    assert (row.state, row.attempt, row.confirmed_hash) == ("draft", 2, None)
    # Already at the service: taken back there, if it still has it.
    assert await post.send("tiktok") == "sent"
    await post.publications.cancel(post.cards["tiktok"], actor=ME)
    assert (await post.row("tiktok")).state == "draft" and post.world.of("tiktok")[0].taken_back
    assert await post.send("facebook") == "sent"
    for _ in range(3):  # the network has it now
        await (
            post.deps.accounts().publishers.open("zernio").status(post.world.of("facebook")[0].ref)
        )
    with pytest.raises(InvalidStateTransition, match="trop tard"):
        await post.publications.cancel(post.cards["facebook"], actor=ME)
    assert (await post.row("facebook")).state == "sent"


async def test_an_hour_missed_by_far_is_a_person_s(post: Post) -> None:
    await post.confirm("x", "tiktok")
    await post.put("x", confirmed_at=ago(hours=13))
    await post.put("tiktok", confirmed_at=ago(hours=11))
    assert ((await post.go("x")).problem or {}) == {"error": "late"}
    assert (await post.go("tiktok")).state == "published"


async def test_what_was_confirmed_is_compared_before_it_leaves(post: Post) -> None:
    await post.confirm("x")
    await post.put("x", body="Changé dans la base")
    row = await post.go("x")
    assert (row.state, row.problem) == ("failed", {"error": "changed"})
    assert post.world.of("x") == []


async def test_a_network_that_says_nothing(
    db: Database, migrated_url: str, object_store: ObjectStore, tmp_path: Path
) -> None:
    post = await ready(db, migrated_url, object_store, tmp_path, config=quick(give_up_h=1))
    post.world.ready_after = 1000
    await post.confirm("tiktok")
    assert await post.send("tiktok") == "sent"
    await post.put("tiktok", sent_at=ago(minutes=59))
    await post.deps.sending().look(post.cards["tiktok"])
    assert (await post.row("tiktok")).state == "sent"
    await post.put("tiktok", sent_at=ago(minutes=61))
    row = await post.go("tiktok")
    assert (row.state, (row.problem or {})["error"]) == ("attention", "silent")


async def test_looks_grow_apart(
    db: Database, migrated_url: str, object_store: ObjectStore, tmp_path: Path
) -> None:
    real = {"first_look_s": 20, "slowest_look_s": 1800}
    post = await ready(db, migrated_url, object_store, tmp_path, config=quick(**real))
    await post.confirm("x")
    await post.send("x")
    waits = []
    for since in (1, 40, 600, 7200):
        await post.put("x", sent_at=ago(seconds=since))
        waits.append(round((await post.next("x")).wait_s))
    assert waits == [20, 40, 600, 1800]


async def test_the_words_sent_again_are_not_the_former_ones(post: Post) -> None:
    """Buffer finds a post by its words: a first one that failed is never taken for the second."""
    post.world.next("tiktok", "refused_later")
    await post.confirm("tiktok")
    first = await post.go("tiktok")
    assert first.state == "failed"
    async with post.deps.db.session() as s:
        await post.publications.retry(s, first.id, actor=ME)
    async with post.deps.db.session() as s:
        row = await post.publications.locked(s, first.id)
        assert first.external_ref in await post.publications.known_refs(s, row)


async def test_an_error_nobody_expected(post: Post) -> None:
    await post.confirm("x", "tiktok")
    await post.put("x", state="sending", sent_at=ago(seconds=5))
    for network in ("x", "tiktok"):
        await post.deps.sending().stop(post.cards[network], "internal_error")
    assert (await post.row("x")).state == "attention"
    assert ((await post.row("tiktok")).problem or {})["error"] == "studio"
