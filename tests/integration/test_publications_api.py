"""D-07: the routes of the « Diffusion » tab, from the first card to its result."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from services.api.main import create_app
from services.worker.main import studio_deps
from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.distribution.fake import FakeNetworks
from studio_core.distribution.publishers import Publishers
from studio_core.providers.fake import FakeLLM
from tests.integration.conftest import RecordingLauncher, make_settings, make_token
from tests.posting import Post, quick
from tests.released import released

pytestmark = pytest.mark.integration
AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:showrunner'})}"}


def words(call: Any) -> dict[str, Any]:
    """Claude's answer: a post for each network the prompt asks for."""
    asked = [
        n for n in ("tiktok", "instagram", "youtube", "facebook", "x") if f"`{n}`" in call.prompt
    ]
    return {
        "posts": [
            {
                "network": n,
                "title": "Le phare s’éteint ce soir" if n == "youtube" else "",
                "text": f"Mira n’a qu’une bougie. #{n}",
                "tags": ["phare", "animation"] if n == "youtube" else [],
            }
            for n in asked
        ]
    }


@dataclass
class Console:
    api: httpx.AsyncClient
    launcher: RecordingLauncher
    post: Post
    llm: FakeLLM
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def root(self) -> str:
        return f"/api/v1/episodes/{self.post.episode}"

    async def read(self) -> dict[str, Any]:
        r = await self.api.get(f"{self.root}/distribution")
        assert r.status_code == 200, r.text
        return dict(r.json())

    async def cards(self) -> dict[str, dict[str, Any]]:
        found = {c["network"]: c for c in (await self.read())["cards"]}
        self.post.cards = {n: c["id"] for n, c in found.items()}  # type: ignore[misc]
        return found

    async def prepared(self) -> dict[str, dict[str, Any]]:
        assert (await self.api.post(f"{self.root}/distribution")).status_code == 200
        cards = await self.cards()
        r = await self.api.patch(
            f"/api/v1/publications/{cards['youtube']['id']}", json={"made_for_kids": False}
        )
        assert r.status_code == 200, r.text
        return await self.cards()

    async def send(self, *networks: str, **headers: str) -> httpx.Response:
        cards = await self.cards()
        chosen = [cards[n] for n in networks or cards]
        body = {"cards": [{"id": c["id"], "fingerprint": c["fingerprint"]} for c in chosen]}
        return await self.api.post(f"{self.root}/distribution/send", json=body, headers=headers)


@pytest.fixture
async def console(
    db: Database, migrated_url: str, object_store: ObjectStore, tmp_path: Path
) -> AsyncIterator[Console]:
    world, llm = FakeNetworks.demo(), FakeLLM()
    llm.on(purpose="distribution.texts", respond=words)
    publishers = Publishers(quick(), fakes=world)
    settings = make_settings(migrated_url)
    app = create_app(settings, assist_llm=llm, publishers=publishers)
    app.state.launcher = launcher = RecordingLauncher()
    deps = studio_deps(settings, db, object_store, llm=llm, publishers=publishers)
    post = Post(deps, world, await released(deps, tmp_path))
    await deps.accounts().check()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={"Authorization": f"Bearer {make_token()}"},
        ) as api:
            yield Console(api, launcher, post, llm)
    await app.state.db.dispose()


async def test_from_the_first_card_to_the_link(console: Console) -> None:
    before = await console.read()
    assert before["cards"] == [] and len(before["without"]) == 5
    assert [f["key"] for f in before["files"]] == ["direct", "clean", "wide"]
    cards = await console.prepared()
    assert list(cards) == ["tiktok", "instagram", "youtube", "facebook", "x"]
    assert cards["youtube"]["format"] == "Short" and cards["facebook"]["format"] == "Reel"
    assert all(c["refusals"] == [] and c["ai_generated"] for c in cards.values())
    assert (await console.read())["without"] == []

    sent = await console.send()
    assert sent.status_code == 200, sent.text
    assert {c["state"] for c in sent.json()["cards"]} == {"scheduled"}
    assert {str(i) for i in console.launcher.publications} == {c["id"] for c in cards.values()}
    # A double click, or the same page opened twice: nothing more.
    again = await console.api.post(
        f"{console.root}/distribution/send",
        json={"cards": [{"id": c["id"], "fingerprint": c["fingerprint"]} for c in cards.values()]},
    )
    assert again.status_code == 200 and len(console.launcher.publications) == 5

    for network in cards:
        await console.post.go(network)  # type: ignore[arg-type]
    done = await console.cards()
    assert {c["state"] for c in done.values()} == {"published"}
    assert all(c["url"] and not c["cancellable"] for c in done.values())
    events = await console.api.get(f"/api/v1/publications/{done['x']['id']}/events")
    told = [(e["kind"], e["data"].get("what") or e["data"].get("state")) for e in events.json()]
    assert told[0] == ("decision", "prepared") and told[-1] == ("state", "published")
    assert "Bearer" not in events.text


async def test_nothing_leaves_when_the_worker_cannot_be_told(console: Console) -> None:
    await console.prepared()
    console.launcher.down = True
    refused = await console.send("x", "tiktok")
    assert refused.status_code == 503
    cards = await console.cards()
    assert (cards["x"]["state"], cards["tiktok"]["state"]) == ("draft", "draft")
    assert cards["x"]["confirmed_at"] is None
    console.launcher.down = False
    assert (await console.send("x")).status_code == 200


async def test_only_a_person_sends(console: Console) -> None:
    cards = await console.prepared()
    refused = await console.send("x", **AGENT)
    assert refused.status_code == 403
    for what, body in (("retry", None), ("cancel", None), ("resolve", {"online": True})):
        r = await console.api.post(
            f"/api/v1/publications/{cards['x']['id']}/{what}",
            json=body,
            headers=AGENT,
        )
        assert r.status_code == 403, what
    assert console.launcher.publications == []


async def test_a_card_read_before_it_changed_is_not_sent(console: Console) -> None:
    cards = await console.prepared()
    changed = await console.api.patch(
        f"/api/v1/publications/{cards['x']['id']}", json={"body": "Autre chose"}
    )
    assert changed.json()["fingerprint"] != cards["x"]["fingerprint"]
    old = {"cards": [{"id": cards["x"]["id"], "fingerprint": cards["x"]["fingerprint"]}]}
    refused = await console.api.post(f"{console.root}/distribution/send", json=old)
    assert refused.status_code == 409 and "a changé" in refused.json()["detail"]


async def test_scheduled_then_taken_back(console: Console) -> None:
    cards = await console.prepared()
    card = f"/api/v1/publications/{cards['x']['id']}"
    hour = (datetime.now(UTC) + timedelta(hours=4)).isoformat()
    assert (await console.api.patch(card, json={"due_at": hour})).status_code == 200
    assert (await console.api.patch(card, json={"due_at": "2030-01-01T10:00"})).status_code == 422
    assert (await console.send("x")).status_code == 200
    back = await console.api.post(f"{card}/cancel")
    assert (back.json()["state"], back.json()["cancellable"]) == ("draft", False)
    assert len(console.launcher.publications) == 2  # sent, then told to read it again
    assert (await console.api.delete(card)).status_code == 204
    read = await console.read()
    assert "x" not in {c["network"] for c in read["cards"]}
    assert [a["network"] for a in read["without"]] == ["x"]


async def test_what_needs_a_person_is_in_the_queue(console: Console) -> None:
    await console.prepared()
    console.post.world.next("youtube", "refused_later")
    await console.send("youtube", "tiktok", "x")
    for network in ("youtube", "x"):
        await console.post.go(network)  # type: ignore[arg-type]
    await console.post.put("tiktok", state="attention", problem={"error": "uncertain"})
    queue = (await console.api.get("/api/v1/review-queue?kind=publication")).json()
    assert queue["counts"]["publication"] == 2
    found = {i["publication"]["network"]: i for i in queue["items"]}
    assert set(found) == {"youtube", "tiktok"}
    assert found["youtube"]["publication"]["problem"]["error"] == "refused"
    assert found["youtube"]["episode"]["title"] and found["youtube"]["thumbnail_asset_id"]

    youtube, tiktok = found["youtube"]["id"], found["tiktok"]["id"]
    again = await console.api.post(f"/api/v1/publications/{youtube}/retry")
    assert (again.json()["state"], str(console.launcher.publications[-1])) == ("scheduled", youtube)
    seen = await console.api.post(
        f"/api/v1/publications/{tiktok}/resolve",
        json={"online": True, "url": "https://www.tiktok.com/@studio/video/1"},
    )
    assert (seen.json()["state"], seen.json()["url"]) == (
        "published",
        "https://www.tiktok.com/@studio/video/1",
    )
    bad = {"online": True, "url": "javascript:alert(1)"}
    r = await console.api.post(f"/api/v1/publications/{tiktok}/resolve", json=bad)
    assert r.status_code == 422
    counts = (await console.api.get("/api/v1/review-queue/counts")).json()
    assert counts["publication"] == 0


async def test_the_same_file_again(console: Console) -> None:
    cards = await console.prepared()
    await console.send("x")
    await console.post.go("x")
    new = {"account_id": cards["x"]["account"]["id"]}
    refused = await console.api.post(f"{console.root}/publications", json=new)
    assert refused.status_code == 409
    more = await console.api.post(f"{console.root}/publications", json={**new, "again": True})
    assert more.status_code == 201
    rounds = [(c["round"], c["state"]) for c in more.json()["cards"] if c["network"] == "x"]
    assert rounds == [(1, "published"), (2, "draft")]


async def test_the_wide_version_is_asked_for_once(console: Console) -> None:
    asked = await console.api.post(f"{console.root}/distribution/wide")
    assert asked.status_code == 202 and console.launcher.wides == [console.post.episode]
    console.launcher.running = True
    wide = next(f for f in (await console.read())["files"] if f["key"] == "wide")
    assert (wide["asset"], wide["making"]) == (None, True)
    await console.post.deps.episode_files().make_wide(console.post.episode)
    wide = next(f for f in (await console.read())["files"] if f["key"] == "wide")
    assert wide["asset"]["width"] > wide["asset"]["height"] and not wide["making"]
    await console.api.post(f"{console.root}/distribution/wide")
    assert len(console.launcher.wides) == 1


async def test_claude_writes_the_words(console: Console, db: Database) -> None:
    cards = await console.prepared()
    asked = await console.api.post(f"{console.root}/distribution/texts/estimate", json={})
    price = asked.json()
    assert 0.03 < price["estimated_usd"] < 0.06 and not price["requires_confirmation"]
    assert [c["scope"] for c in price["caps"]] == ["daily"]  # never the episode's budget
    assert console.llm.calls == []

    # One card is agreed already: Claude does not touch it.
    await console.send("facebook")
    async with db.session() as s:
        spent = (await s.get_one(models.Episode, console.post.episode)).spent_usd
    done = await console.api.post(
        f"{console.root}/distribution/texts", json={}, headers={"Idempotency-Key": "once"}
    )
    assert done.status_code == 200, done.text
    after = {c["network"]: c for c in done.json()["cards"]}
    assert after["youtube"]["title"] == "Le phare s’éteint ce soir"
    assert after["youtube"]["tags"] == ["phare", "animation"]
    assert after["x"]["body"] == "Mira n’a qu’une bougie. #x"
    assert after["facebook"]["body"] == cards["facebook"]["body"]
    assert {c["state"] for n, c in after.items() if n != "facebook"} == {"draft"}
    [call] = console.llm.calls
    assert call.system and "`facebook`" not in call.prompt and "280 characters" in call.prompt
    # The network lost the answer: asked again, it is not paid twice.
    await console.api.post(
        f"{console.root}/distribution/texts", json={}, headers={"Idempotency-Key": "once"}
    )
    assert len(console.llm.calls) == 1

    async with db.session() as s:
        e = models.CostLedgerEntry
        rows = (await s.scalars(select(e).where(e.kind == "settlement"))).all()
        assert [(r.scope, r.episode_id) for r in rows] == [("distribution", console.post.episode)]
        episode = await s.get_one(models.Episode, console.post.episode)
        assert (episode.spent_usd, episode.reserved_usd) == (spent, Decimal(0))
    report = (await console.api.get("/api/v1/costs")).json()
    assert [g["key"] for g in report["by_space"]] == ["distribution"]
    assert report["by_episode"][0]["key"] == str(console.post.episode)


async def test_words_no_network_would_take_go_back_to_claude(console: Console) -> None:
    await console.prepared()
    console.llm.responders.clear()
    answers = iter(["a" * 281, "Trois mots."])

    def respond(call: Any) -> dict[str, Any]:
        text = next(answers)
        return {"posts": [{"network": "x", "title": "", "text": text, "tags": []}]}

    console.llm.on(purpose="distribution.texts", respond=respond)
    only = {"cards": [(await console.cards())["x"]["id"]]}
    done = await console.api.post(f"{console.root}/distribution/texts", json=only)
    assert done.status_code == 200, done.text
    assert len(console.llm.calls) == 2 and "281" in console.llm.calls[1].prompt
    assert {c["body"] for c in done.json()["cards"] if c["network"] == "x"} == {"Trois mots."}


async def test_an_episode_that_is_not_published_has_nothing_to_send(console: Console) -> None:
    async with console.post.deps.db.session() as s:
        (await s.get_one(models.Episode, console.post.episode)).status = "final_review"
    assert await console.read() == {"files": [], "cards": [], "without": []}
    assert (await console.api.post(f"{console.root}/distribution")).status_code == 409
