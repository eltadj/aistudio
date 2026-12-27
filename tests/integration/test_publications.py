"""D-06: what a person prepares, confirms and takes back, account by account."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.distribution.base import Network
from studio_core.distribution.publications import Changes
from studio_core.errors import (
    AlreadyExists,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
)
from tests.posting import ME, Post, ago, ready

pytestmark = pytest.mark.integration


@pytest.fixture
async def post(db: Database, migrated_url: str, object_store: ObjectStore, tmp_path: Path) -> Post:
    return await ready(db, migrated_url, object_store, tmp_path)


async def test_a_card_for_each_connected_account(post: Post) -> None:
    cards = await post.all()
    assert list(cards) == ["tiktok", "instagram", "youtube", "facebook", "x"]
    assert {c.row.state for c in cards.values()} == {"draft"}
    assert {(c.row.file_key, c.post.ai_generated, c.row.round) for c in cards.values()} == {
        ("direct", True, 1)
    }
    assert cards["youtube"].post.title == "Le phare s’éteint"
    assert (cards["tiktok"].post.title, cards["tiktok"].post.text) == ("", "Le phare s’éteint")
    # Asked again, nothing more; and an account that must be connected again gets none.
    async with post.deps.db.session() as s:
        assert await post.publications.prepare(s, post.episode, actor=ME) == 0
    assert await post.count() == 5


async def test_only_what_was_shown_is_confirmed(post: Post) -> None:
    shown = (await post.all())["tiktok"].fingerprint
    await post.edit("tiktok", body="Une autre phrase")
    async with post.deps.db.session() as s:
        with pytest.raises(InvalidStateTransition, match="a changé"):
            await post.publications.confirm(
                s, post.episode, {post.cards["tiktok"]: shown}, actor=ME
            )
    row = await post.row("tiktok")
    assert (row.state, row.confirmed_hash) == ("draft", None)


async def test_all_or_none(post: Post) -> None:
    """One card nobody would take, and none of them leaves."""
    await post.edit("x", body="a" * 281)
    with pytest.raises(InvalidInput, match="281"):
        await post.confirm("tiktok", "x")
    assert (await post.row("tiktok")).state == "draft"


async def test_twice_is_once(post: Post) -> None:
    shown = {post.cards["x"]: (await post.all())["x"].fingerprint}
    for expected in (1, 0):
        async with post.deps.db.session() as s:
            agreed = await post.publications.confirm(s, post.episode, shown, actor=ME)
            assert len(agreed) == expected
    row = await post.row("x")
    assert (row.state, row.confirmed_by, row.attempt) == ("scheduled", ME, 1)
    told = [d for d in await post.journal("x", "decision") if d["what"] == "confirmed"]
    assert len(told) == 1
    assert (told[0]["account"], told[0]["text"]) == ("@studiodemo", "Le phare s’éteint")


async def test_a_confirmed_card_that_changes_waits_again(post: Post) -> None:
    before = await post.row("x")
    await post.confirm("x")
    await post.edit("x", due_at=datetime.now(UTC) + timedelta(days=1))
    row = await post.row("x")
    assert (row.state, row.confirmed_hash, row.confirmed_by) == ("draft", None, None)
    assert row.key != before.key


async def test_an_hour_that_is_past(post: Post) -> None:
    await post.edit("x", due_at=ago(minutes=1))
    assert [r.code for r in (await post.all())["x"].refusals] == ["past"]
    with pytest.raises(InvalidInput):
        await post.confirm("x")
    await post.edit("x", due_at=None)
    await post.confirm("x")


async def test_the_thumbnail_is_of_the_file_that_leaves(post: Post) -> None:
    await post.edit("youtube", thumbnail_at_s=2.0, tags=["#animation", "phare", " phare "])
    card = (await post.all())["youtube"]
    assert card.thumbnail is not None and card.post.tags == ("animation", "phare")
    before, blue = card.fingerprint, card.thumbnail.sha256
    await post.edit("youtube", file_key="clean")
    card = (await post.all())["youtube"]
    assert card.row.file_key == "clean" and card.fingerprint != before
    assert card.thumbnail is not None and card.post.thumbnail_at_s == 2.0
    assert card.thumbnail.sha256 != blue  # the same second of the other film, which is green
    await post.edit("youtube", thumbnail_at_s=None)
    assert (await post.all())["youtube"].thumbnail is None


async def test_the_same_file_twice_is_a_gesture_of_its_own(post: Post) -> None:
    await post.edit("x", body="Premier passage")
    await post.confirm("x")
    row = await post.row("x")
    async with post.deps.db.session() as s:
        with pytest.raises(AlreadyExists, match="carte"):
            await post.publications.add(s, post.episode, row.account_id, actor=ME, again=True)
    assert (await post.go("x")).state == "published"
    async with post.deps.db.session() as s:
        with pytest.raises(AlreadyExists, match="déjà partie"):
            await post.publications.add(s, post.episode, row.account_id, actor=ME)
    async with post.deps.db.session() as s:
        other = await post.publications.add(
            s, post.episode, row.account_id, actor=ME, file_key="clean"
        )
        again = await post.publications.add(s, post.episode, row.account_id, actor=ME, again=True)
        assert (other.round, other.body) == (1, "Le phare s’éteint")
        assert (again.round, again.body, again.state) == (2, "Premier passage", "draft")
        # A card cannot become one that already left either.
        with pytest.raises(AlreadyExists):
            await post.publications.edit(s, other.id, Changes(file_key="direct"), actor=ME)


async def test_put_aside_and_made_again(post: Post) -> None:
    async with post.deps.db.session() as s:
        await post.publications.remove(s, post.cards["facebook"], actor=ME)
    assert "facebook" not in await post.all()
    async with post.deps.db.session() as s:
        assert await post.publications.prepare(s, post.episode, actor=ME) == 1
    assert (await post.all())["facebook"].row.round == 2


@pytest.mark.parametrize("state", ["sending", "sent", "published", "attention"])
async def test_what_left_is_not_changed(post: Post, state: str) -> None:
    await post.confirm("x")
    await post.put("x", state=state, sent_at=ago(seconds=1))
    with pytest.raises(InvalidStateTransition):
        await post.edit("x", body="Trop tard")
    async with post.deps.db.session() as s:
        with pytest.raises(InvalidStateTransition):
            await post.publications.remove(s, post.cards["x"], actor=ME)
    if state != "sent":
        with pytest.raises(InvalidStateTransition):
            await post.publications.cancel(post.cards["x"], actor=ME)


async def test_nothing_of_an_episode_that_is_not_published(post: Post) -> None:
    async with post.deps.db.session() as s:
        (await s.get_one(models.Episode, post.episode)).status = "final_review"
    async with post.deps.db.session() as s:
        with pytest.raises(InvalidStateTransition):
            await post.publications.add(
                s, post.episode, (await post.row("x")).account_id, actor=ME, file_key="clean"
            )
        with pytest.raises(NotFound):
            await post.publications.add(s, post.episode, uuid.uuid4(), actor=ME)


async def test_a_person_answers_what_nobody_knows(post: Post) -> None:
    there: list[Network] = ["tiktok", "x"]
    await post.confirm(*there)
    for network in there:
        await post.put(network, state="attention", problem={"error": "uncertain"})
    async with post.deps.db.session() as s:
        await post.publications.resolve(
            s, post.cards["x"], online=True, url="https://x.example/1", actor=ME
        )
        await post.publications.resolve(s, post.cards["tiktok"], online=False, actor=ME)
    online, again = await post.row("x"), await post.row("tiktok")
    assert (online.state, online.url, online.problem) == ("published", "https://x.example/1", None)
    assert (again.state, again.attempt) == ("scheduled", 2)
    with pytest.raises(InvalidStateTransition):
        async with post.deps.db.session() as s:
            await post.publications.resolve(s, post.cards["x"], online=True, actor=ME)
