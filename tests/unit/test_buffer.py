"""D-05: what Buffer is asked, word for word, and what its answers mean."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from scripts.recorded_networks import BufferWorld
from studio_core.distribution.base import MediaSource, Network, Post
from studio_core.distribution.buffer import (
    BufferMemory,
    BufferPublisher,
    outcome_of,
    quota_of,
)
from studio_core.errors import (
    AccessLost,
    DeliveryRefused,
    DeliveryUnavailable,
    DeliveryUncertain,
    QuotaReached,
)
from tests.unit.test_distribution_contract import CONFIG, post_for

DATA = bytes(range(256)) * 4000


@pytest.fixture
def world() -> BufferWorld:
    return BufferWorld()


@pytest.fixture
def buffer(world: BufferWorld) -> BufferPublisher:
    return BufferPublisher(CONFIG, SecretStr(world.key), BufferMemory(), world.transport())


@pytest.fixture
def media(tmp_path: Path) -> MediaSource:
    video = tmp_path / "ep01.mp4"
    video.write_bytes(DATA)
    return MediaSource(video, "ep01.mp4")


async def _post(buffer: BufferPublisher, network: Network, **changes: Any) -> Post:
    account = next(a for a in await buffer.accounts() if a.network == network)
    return post_for(account, **changes)


@pytest.mark.parametrize(
    ("network", "video", "metadata"),
    [
        (
            "tiktok",
            {"id": "as-1", "metadata": {"thumbnailOffset": 3200}},
            {"tiktok": {"isAiGenerated": True}},
        ),
        (
            "instagram",
            {"id": "as-1", "metadata": {"thumbnailOffset": 3200}},
            {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}},
        ),
        ("x", {"id": "as-1"}, {"twitter": {"isAiGenerated": True}}),
    ],
)
async def test_the_post_of_each_network(
    buffer: BufferPublisher,
    world: BufferWorld,
    media: MediaSource,
    network: Network,
    video: dict[str, Any],
    metadata: dict[str, Any],
) -> None:
    post = await _post(buffer, network)
    await buffer.submit(post, media, "studio-1")
    assert world.inputs == [
        {
            "channelId": post.account,
            "text": "Épisode 1. Que cache la lumière du phare ? #animation",
            "schedulingType": "automatic",
            "mode": "shareNow",
            "assets": [{"video": video}],
            "metadata": metadata,
        }
    ]
    assert world.assets == {"as-1": DATA}  # the exact file, whole


async def test_a_large_file_goes_in_parts(world: BufferWorld, media: MediaSource) -> None:
    service = CONFIG.providers["buffer"].model_copy(update={"part_mb": 0.3})
    config = CONFIG.model_copy(update={"providers": {**CONFIG.providers, "buffer": service}})
    buffer = BufferPublisher(config, SecretStr(world.key), BufferMemory(), world.transport())
    await buffer.submit(await _post(buffer, "tiktok"), media, "studio-1")
    assert list(world.assets.values()) == [DATA]
    starts = [e.request.get("from") for e in buffer.exchanges if e.asked == "upload"]
    assert starts == [None, 0, 300_000, 600_000, 900_000]


async def test_the_key_only_goes_to_buffer(world: BufferWorld, media: MediaSource) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.host.endswith("buffer.com")
        if request.url.host == "uploads.buffer.com":
            return httpx.Response(201, headers={"Location": "https://elsewhere.example/1"})
        return world.answer(request)

    service = CONFIG.providers["buffer"].model_copy(update={"part_mb": 0.3})
    config = CONFIG.model_copy(update={"providers": {**CONFIG.providers, "buffer": service}})
    transport = httpx.MockTransport(answer)
    buffer = BufferPublisher(config, SecretStr(world.key), BufferMemory(), transport)
    with pytest.raises(DeliveryUnavailable):
        await buffer.submit(await _post(buffer, "tiktok"), media, "studio-1")


async def test_results_are_read_together(
    buffer: BufferPublisher, world: BufferWorld, media: MediaSource
) -> None:
    """Three posts looked at in the same minute cost one request (3,000 a month on a free key)."""
    memory, refs = BufferMemory(), []
    networks: tuple[Network, ...] = ("tiktok", "instagram", "x")
    for network in networks:
        post = await _post(buffer, network)
        refs.append((await buffer.submit(post, media, f"studio-{network}")).ref)
    world.asked.clear()
    for ref in refs:
        one = BufferPublisher(CONFIG, SecretStr(world.key), memory, world.transport())
        assert (await one.status(ref)).state == "waiting"
    assert [name for name, _ in world.asked] == ["Organizations", "Posts"]


async def test_a_post_that_is_not_among_the_latest_is_read_alone(
    buffer: BufferPublisher, world: BufferWorld, media: MediaSource
) -> None:
    sent = await buffer.submit(await _post(buffer, "x"), media, "studio-1")
    world.posts[0]["createdAt"] = "2026-01-01T00:00:00+00:00"
    assert (await buffer.status(sent.ref)).state == "waiting"
    assert [name for name, _ in world.asked][-2:] == ["Posts", "Post"]
    world.posts.clear()
    assert (await buffer.status(sent.ref)).state == "cancelled"


async def test_accounts_that_cannot_publish(buffer: BufferPublisher, world: BufferWorld) -> None:
    world.channels[0]["isDisconnected"] = True
    world.channels[1]["type"] = "profile"
    world.channels[2]["isLocked"] = True
    found = {a.network: a.state for a in await buffer.accounts()}
    assert found == {"tiktok": "reconnect", "instagram": "blocked", "x": "blocked"}


async def test_the_quota_is_that_of_the_month(buffer: BufferPublisher) -> None:
    await buffer.accounts()
    quota = buffer.exchanges[-1].quota
    assert quota is not None
    assert (quota.left, quota.limit, quota.days) == (2998, 3000, 30)
    assert quota_of(httpx.Headers({})) is None
    lines = [
        ("RateLimit", '"15m"; r=0; t=753'),
        ("RateLimit-Policy", '"15m"; q=150; w=900; pk=:Zg:'),
    ]
    tripped = quota_of(httpx.Headers(lines))
    assert tripped is not None and (tripped.left, tripped.resets_in_s) == (0, 753)


@pytest.mark.parametrize(
    ("answer", "error", "extra"),
    [
        ({"__typename": "LimitReachedError", "message": "Too many"}, QuotaReached, {}),
        (
            {"__typename": "UnauthorizedError", "message": "No"},
            AccessLost,
            {"whose": "account"},
        ),
        ({"__typename": "UnexpectedError", "message": "Oops"}, DeliveryUncertain, {}),
        ({"__typename": "RestProxyError", "message": "Oops"}, DeliveryUncertain, {}),
        (
            {"__typename": "InvalidInputError", "message": "Asset is still processing."},
            DeliveryUnavailable,
            {},
        ),
        (
            {"__typename": "InvalidInputError", "message": "Text is too long"},
            DeliveryRefused,
            {"reason": "InvalidInputError"},
        ),
        ({"__typename": "A new one", "message": "No"}, DeliveryRefused, {"reason": "A new one"}),
        ({}, DeliveryUncertain, {}),
    ],
)
async def test_what_each_refusal_means(
    world: BufferWorld,
    media: MediaSource,
    answer: dict[str, str],
    error: type[Exception],
    extra: dict[str, str],
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if b"mutation CreatePost" in request.content:
            return httpx.Response(200, json={"data": {"createPost": answer}})
        return world.answer(request)

    transport = httpx.MockTransport(respond)
    buffer = BufferPublisher(CONFIG, SecretStr(world.key), BufferMemory(), transport)
    with pytest.raises(error) as raised:
        await buffer.submit(await _post(buffer, "x"), media, "studio-1")
    assert getattr(raised.value, "extra", None) == extra


async def test_a_wrong_key_and_a_full_window(world: BufferWorld) -> None:
    wrong = BufferPublisher(CONFIG, SecretStr("another"), BufferMemory(), world.transport())
    with pytest.raises(AccessLost) as lost:
        await wrong.accounts()
    assert lost.value.extra == {"whose": "key"}
    full = httpx.MockTransport(lambda _: httpx.Response(429, headers={"Retry-After": "753"}))
    buffer = BufferPublisher(CONFIG, SecretStr(world.key), BufferMemory(), full)
    with pytest.raises(QuotaReached) as quota:
        await buffer.accounts()
    assert quota.value.extra == {"retry_after_s": 753.0}


@pytest.mark.parametrize(
    ("said", "error"),
    [
        ("Please reconnect your TikTok account", "access"),
        ("You have reached the daily limit of posts", "quota"),
        ("The video could not be processed", "refused"),
    ],
)
def test_why_a_network_refused(said: str, error: str) -> None:
    outcome = outcome_of({"status": "error", "error": {"message": said}})
    assert (outcome.state, outcome.error, outcome.said) == ("failed", error, said)


def test_a_reminder_is_not_a_publication() -> None:
    assert outcome_of({"status": "sent", "notificationStatus": "notified"}).state == "waiting"
    assert outcome_of({"status": "sent"}).state == "published"


async def test_the_journal_keeps_neither_key_nor_query(
    buffer: BufferPublisher, world: BufferWorld, media: MediaSource
) -> None:
    await buffer.submit(await _post(buffer, "x"), media, "studio-1")
    said = json.dumps([[e.request, e.answer] for e in buffer.exchanges], default=str)
    assert world.key not in said and "mutation" not in said
