"""D-04: what Zernio is asked, word for word, and what its answers mean."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from scripts.recorded_networks import ZernioWorld, error
from studio_core.distribution import signed
from studio_core.distribution.base import MediaSource
from studio_core.distribution.zernio import ZernioPublisher, message_of, outcome_of
from studio_core.errors import (
    AccessLost,
    BadSignature,
    DeliveryRefused,
    DeliveryUnavailable,
    DeliveryUncertain,
)
from tests.unit.test_distribution_contract import CONFIG, facts, post_for

NOW = datetime(2026, 12, 27, 18, 0, tzinfo=UTC)
SECRET = SecretStr("whsec_c3R1ZGlvLXN0dWRpby1zdHVkaW8tc3R1ZGlv")


@pytest.fixture
def world() -> ZernioWorld:
    return ZernioWorld()


@pytest.fixture
def zernio(world: ZernioWorld) -> ZernioPublisher:
    return ZernioPublisher(CONFIG, SecretStr(world.key), world.transport())


@pytest.fixture
def media(tmp_path: Path) -> MediaSource:
    video, image = tmp_path / "ep01.mp4", tmp_path / "miniature.jpg"
    video.write_bytes(b"v" * 3_000_000)
    image.write_bytes(b"\xff\xd8\xff image")
    return MediaSource(video, "ep01.mp4", image)


async def test_the_request_of_a_youtube_short(
    zernio: ZernioPublisher, world: ZernioWorld, media: MediaSource
) -> None:
    account = (await zernio.accounts())[0]
    await zernio.submit(post_for(account, visibility="private"), media, "studio-1")
    assert world.bodies == [
        {
            "content": "Épisode 1. Que cache la lumière du phare ? #animation",
            "mediaItems": [
                {
                    "type": "video",
                    "url": "https://media.zernio.com/up-1",
                    "thumbnail": "https://media.zernio.com/up-2",
                }
            ],
            "platforms": [
                {
                    "platform": "youtube",
                    "accountId": "yt-1",
                    "platformOptions": {
                        "title": "Le phare s’éteint",
                        "visibility": "private",
                        "madeForKids": False,
                        "containsSyntheticMedia": True,
                        "categoryId": "24",
                        "defaultLanguage": "fr",
                        "defaultAudioLanguage": "fr",
                        "tags": ["animation", "phare"],
                    },
                }
            ],
            "publishNow": True,
            "externalId": "studio-1",
        }
    ]
    assert world.stored["up-1"] == b"v" * 3_000_000  # the exact file, whole
    asked = next(r for r in world.seen if r.url.path == "/v2/posts")
    assert asked.headers["Idempotency-Key"] == "studio-1"


async def test_a_facebook_reel_and_a_draft_of_the_page(
    zernio: ZernioPublisher, world: ZernioWorld, media: MediaSource
) -> None:
    page = (await zernio.accounts())[1]
    await zernio.submit(post_for(page), media, "studio-1")
    wide = facts(width=1920, height=1080)
    await zernio.submit(
        post_for(page, file=wide, format="video", visibility="draft", ai_generated=False),
        media,
        "studio-2",
    )
    options = [b["platforms"][0].get("platformOptions") for b in world.bodies]
    assert options == [
        {"isAiGenerated": True, "contentType": "reel"},
        {"isAiGenerated": False, "draft": True},
    ]


async def test_the_same_sending_twice_makes_one_post(
    zernio: ZernioPublisher, world: ZernioWorld, media: MediaSource
) -> None:
    account = (await zernio.accounts())[0]
    first = await zernio.submit(post_for(account), media, "studio-1")
    again = await zernio.submit(post_for(account), media, "studio-1")
    assert (first.ref, len(world.posts), len(world.uploads)) == (again.ref, 1, 2)


async def test_a_key_seen_with_other_words_gives_the_post_that_left(
    zernio: ZernioPublisher, world: ZernioWorld, media: MediaSource
) -> None:
    account = (await zernio.accounts())[0]
    first = await zernio.submit(post_for(account), media, "studio-1")
    assert (await zernio.submit(post_for(account, text="Autre"), media, "studio-1")) == first


async def test_the_same_content_from_elsewhere_is_refused(
    world: ZernioWorld, media: MediaSource
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v2/posts":
            return error(409, "duplicate_content", "Already posted", details={"existingPostId": 1})
        return world.answer(request)

    zernio = ZernioPublisher(CONFIG, SecretStr(world.key), httpx.MockTransport(answer))
    account = (await zernio.accounts())[0]
    with pytest.raises(DeliveryRefused) as refused:
        await zernio.submit(post_for(account), media, "studio-1")
    assert refused.value.extra == {"reason": "duplicate"}


async def test_a_wrong_key_is_not_a_lost_account(world: ZernioWorld) -> None:
    zernio = ZernioPublisher(CONFIG, SecretStr("another"), world.transport())
    with pytest.raises(AccessLost) as lost:
        await zernio.accounts()
    assert lost.value.extra == {"whose": "key"}


async def test_what_no_answer_means(world: ZernioWorld, media: MediaSource) -> None:
    """Before the post is asked for, nothing left; after, nobody knows."""
    fails = {"at": "/v2/media/uploads", "with": httpx.ReadTimeout("late")}

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == fails["at"] and request.method == "POST":
            raise fails["with"]  # type: ignore[misc]
        return world.answer(request)

    zernio = ZernioPublisher(CONFIG, SecretStr(world.key), httpx.MockTransport(answer))
    post = post_for((await zernio.accounts())[0])
    with pytest.raises(DeliveryUnavailable):
        await zernio.submit(post, media, "studio-1")
    fails.update({"at": "/v2/posts"})
    with pytest.raises(DeliveryUncertain):
        await zernio.submit(post, media, "studio-1")
    fails.update({"with": httpx.ConnectError("refused")})  # its bytes never went out
    with pytest.raises(DeliveryUnavailable):
        await zernio.submit(post, media, "studio-1")
    assert zernio.exchanges[-1].answer == {"failure": "ConnectError"}


async def test_an_account_the_network_closed(zernio: ZernioPublisher, world: ZernioWorld) -> None:
    world.accounts[0]["needsReconnection"] = True
    world.accounts[1]["platformStatus"] = "restricted"
    world.accounts.append(world._account("yt-2", "youtube", "Autre", status="parked"))
    states = {a.external_id: (a.state, a.long_videos) for a in await zernio.accounts()}
    assert states == {
        "yt-1": ("reconnect", True),
        "fb-1": ("blocked", None),
        "yt-2": ("blocked", None),
    }


async def test_taken_back_only_before_its_turn(
    zernio: ZernioPublisher, world: ZernioWorld, media: MediaSource
) -> None:
    account = (await zernio.accounts())[0]
    first = await zernio.submit(post_for(account), media, "studio-1")
    assert await zernio.cancel(first.ref)
    assert world.posts == []
    assert await zernio.cancel(first.ref)  # gone already
    second = await zernio.submit(post_for(account), media, "studio-2")
    await zernio.status(second.ref)  # it is now being uploaded
    assert not await zernio.cancel(second.ref)
    assert len(world.posts) == 1


@pytest.mark.parametrize(
    ("category", "said"),
    [
        ("auth_expired", "access"),
        ("quota_exhausted", "quota"),
        ("user_content", "refused"),
        ("system_error", "unknown"),
        ("a new one", "unknown"),
    ],
)
def test_why_a_network_refused(category: str, said: str) -> None:
    leg = {"status": "failed", "error": {"message": "Non", "category": category}}
    outcome = outcome_of({"status": "failed", "platforms": [leg]})
    assert (outcome.state, outcome.error, outcome.said) == ("failed", said, "Non")


def test_a_post_that_waits_says_what_for() -> None:
    leg = {"status": "pending", "hold": {"reason": "account_disconnected"}}
    outcome = outcome_of({"status": "scheduled", "platforms": [leg]})
    assert (outcome.state, outcome.said) == ("waiting", "account_disconnected")


# ---------------------------------------------------------------- signed messages


def headers(body: bytes, *, at: datetime = NOW, secret: SecretStr = SECRET) -> dict[str, str]:
    stamp = str(int(at.timestamp()))
    return {
        "webhook-id": "evt_1",
        "webhook-timestamp": stamp,
        "webhook-signature": signed.signature(secret, "evt_1", stamp, body),
    }


def test_the_signature_of_the_standard() -> None:
    """The example of standardwebhooks.com, so that our own code is not its only witness."""
    secret = SecretStr("whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw")
    body = b'{"test": 2432232314}'
    given = signed.signature(secret, "msg_p5jXN8AQM9LWM0D4loKWxJek", "1614265330", body)
    assert given == "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="


def test_a_signed_message_is_believed() -> None:
    body = b'{"id":"evt_1"}'
    verify = signed.verify(headers(body), body, SECRET, now=NOW, max_age_s=300)
    assert verify == "evt_1"
    two = headers(body)
    two["webhook-signature"] = "v1,b3RoZXI= " + two["webhook-signature"]
    assert signed.verify(two, body, SECRET, now=NOW, max_age_s=300) == "evt_1"


@pytest.mark.parametrize(
    "change",
    [
        {"webhook-signature": ""},
        {"webhook-signature": "v1,b3RoZXI="},
        {"webhook-id": "evt_2"},
        {"webhook-timestamp": "yesterday"},
        {"webhook-timestamp": str(int(NOW.timestamp()) + 1)},
    ],
)
def test_nothing_else_is(change: dict[str, str]) -> None:
    body = b"{}"
    with pytest.raises(BadSignature):
        signed.verify({**headers(body), **change}, body, SECRET, now=NOW, max_age_s=300)


def test_neither_another_body_an_old_message_nor_another_secret() -> None:
    body = b"{}"
    with pytest.raises(BadSignature):
        signed.verify(headers(body), b"{ }", SECRET, now=NOW, max_age_s=300)
    with pytest.raises(BadSignature):
        late = NOW + timedelta(seconds=301)
        signed.verify(headers(body), body, SECRET, now=late, max_age_s=300)
    with pytest.raises(BadSignature):
        other = headers(body, secret=SecretStr("another"))
        signed.verify(other, body, SECRET, now=NOW, max_age_s=300)


def test_what_a_message_says() -> None:
    post = {
        "id": "post-1",
        "status": "published",
        "externalId": "studio-1",
        "platforms": [
            {
                "status": "published",
                "publishedAt": "2026-12-27T18:00:00.000Z",
                "platformPostUrl": "https://youtube.com/shorts/abc",
            }
        ],
    }
    body = {"id": "evt_1", "type": "post.published", "data": {"object": post}}
    message = message_of(json.loads(json.dumps(body)))
    assert (message.ref, message.key, message.accounts) == ("post-1", "studio-1", False)
    assert message.outcome is not None
    assert (message.outcome.state, message.outcome.url) == (
        "published",
        "https://youtube.com/shorts/abc",
    )
    cut = message_of({"id": "2", "type": "post.published", "data": {"object": {"id": "post-1"}}})
    assert cut.ref == "post-1" and cut.outcome is None  # cut short: read the post again
    lost = message_of({"id": "3", "type": "account.disconnected", "data": {"object": {"id": "a"}}})
    assert lost.accounts and lost.ref is None


def test_a_secret_without_its_key_opens_to_nobody() -> None:
    """`whsec_` pasted alone decodes to an empty key: a message anybody can sign is refused."""
    empty = SecretStr("whsec_")
    with pytest.raises(BadSignature):
        signed.verify(headers(b"{}", secret=empty), b"{}", empty, now=NOW, max_age_s=300)
