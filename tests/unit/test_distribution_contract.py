"""D-01, D-04, D-05: one contract suite for every service that publishes on the networks.

Each is described by a `Line`: how to open it on a world where things go wrong as asked. The
fake networks come first; Zernio and Buffer answer from recorded pages, never the network."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr

from scripts.recorded_networks import SERVICE_OF, BufferWorld, ZernioWorld
from studio_core.config import load_distribution_config
from studio_core.distribution.base import (
    NETWORKS,
    Account,
    FileFacts,
    MediaSource,
    Network,
    Post,
    Publisher,
)
from studio_core.distribution.buffer import BufferMemory, BufferPublisher
from studio_core.distribution.fake import FakeNetworks, FakePublisher, Trouble
from studio_core.distribution.rules import format_of, served_by
from studio_core.distribution.zernio import ZernioPublisher
from studio_core.errors import AccessLost, DeliveryRefused, DeliveryUncertain, QuotaReached

CONFIG = load_distribution_config(Path(__file__).resolve().parents[2] / "config")
LONG_AGO = timedelta(minutes=5)


def facts(**changes: object) -> FileFacts:
    base: dict[str, object] = {
        "sha256": "a" * 64,
        "bytes": 7_500_000,
        "seconds": 45.0,
        "width": 1080,
        "height": 1920,
        "container": "mp4",
        "video_codec": "h264",
        "audio_codec": "aac",
    }
    return FileFacts.model_validate({**base, **changes})


def post_for(account: Account, **changes: object) -> Post:
    file = facts()
    network = CONFIG.networks[account.network]
    base: dict[str, object] = {
        "network": account.network,
        "account": account.external_id,
        "format": format_of(network, file),
        "title": "Le phare s’éteint" if network.title else "",
        "text": "Épisode 1. Que cache la lumière du phare ? #animation",
        "tags": ("animation", "phare") if network.tags else (),
        "made_for_kids": False if network.asks_kids else None,
        "thumbnail_at_s": 3.2,
        "file": file,
    }
    return Post.model_validate({**base, **changes})


class Line:
    """One service, on a world of its own."""

    provider = ""

    def __init__(self) -> None:
        self.serves: list[Network] = served_by(CONFIG, self.provider)

    def open(self) -> Publisher:
        raise NotImplementedError

    def goes_wrong(self, network: Network, trouble: Trouble) -> None:
        raise NotImplementedError

    def sent(self, network: Network) -> int:
        """How many posts the network has."""
        raise NotImplementedError


class FakeLine(Line):
    def __init__(self, provider: str) -> None:
        self.provider = provider
        super().__init__()
        self.world = FakeNetworks.demo()

    def open(self) -> Publisher:
        return FakePublisher(self.provider, CONFIG, self.world)

    def goes_wrong(self, network: Network, trouble: Trouble) -> None:
        self.world.next(network, trouble)

    def sent(self, network: Network) -> int:
        return len(self.world.of(network))


class ZernioLine(Line):
    provider = "zernio"

    def __init__(self) -> None:
        super().__init__()
        self.world = ZernioWorld()

    def open(self) -> Publisher:
        return ZernioPublisher(CONFIG, SecretStr(self.world.key), self.world.transport())

    def goes_wrong(self, network: Network, trouble: Trouble) -> None:
        self.world.troubles.setdefault(network, []).append(trouble)

    def sent(self, network: Network) -> int:
        return len(self.world.of(network))


class BufferLine(Line):
    provider = "buffer"

    def __init__(self) -> None:
        super().__init__()
        self.world = BufferWorld()
        self.memory = BufferMemory()
        # Read again at every look: the suite looks three times in a row.
        service = CONFIG.providers["buffer"].model_copy(update={"together_s": 0})
        self.config = CONFIG.model_copy(
            update={"providers": {**CONFIG.providers, "buffer": service}}
        )

    def open(self) -> Publisher:
        key = SecretStr(self.world.key)
        return BufferPublisher(self.config, key, self.memory, self.world.transport())

    def goes_wrong(self, network: Network, trouble: Trouble) -> None:
        self.world.troubles.setdefault(SERVICE_OF[network], []).append(trouble)

    def sent(self, network: Network) -> int:
        return len(self.world.of(network))


LINES: list[Callable[[], Line]] = [
    lambda: FakeLine("buffer"),
    lambda: FakeLine("zernio"),
    ZernioLine,
    BufferLine,
]
IDS = ["fake-buffer", "fake-zernio", "zernio", "buffer"]


@pytest.fixture(params=LINES, ids=IDS)
def line(request: pytest.FixtureRequest) -> Line:
    made: Line = request.param()
    return made


@pytest.fixture
def media(tmp_path: Path) -> MediaSource:
    video, image = tmp_path / "ep01.mp4", tmp_path / "miniature.jpg"
    video.write_bytes(b"video" * 1000)
    image.write_bytes(b"\xff\xd8\xff image")
    return MediaSource(video, "ep01-ouverture-directe.mp4", image)


def test_every_network_has_a_service() -> None:
    assert set(CONFIG.networks) == set(NETWORKS)
    assert {n for p in CONFIG.providers for n in served_by(CONFIG, p)} == set(NETWORKS)


async def test_an_adapter_is_a_publisher(line: Line) -> None:
    assert isinstance(line.open(), Publisher)
    assert line.open().provider == line.provider


async def test_the_accounts_of_the_networks_it_serves(line: Line) -> None:
    publisher = line.open()
    accounts = await publisher.accounts()
    assert {a.network for a in accounts} == set(line.serves)
    assert all(a.name and a.external_id and a.state == "connected" for a in accounts)
    assert [e.asked for e in publisher.exchanges][-1] == "accounts"


async def test_a_post_is_sent_then_published(line: Line, media: MediaSource) -> None:
    for account in await line.open().accounts():
        publisher = line.open()
        post = post_for(account)
        assert publisher.check(post, account) == []
        sent = await publisher.submit(post, media, f"studio-{account.network}")
        assert sent.ref
        seen = [await publisher.status(sent.ref) for _ in range(3)]
        assert seen[0].state in ("waiting", "processing", "published")
        assert seen[-1].state == "published"
        assert seen[-1].url and seen[-1].url.startswith("https://")
        assert line.sent(account.network) == 1


async def test_a_lost_answer_is_looked_for_never_sent_again(line: Line, media: MediaSource) -> None:
    account = (await line.open().accounts())[0]
    post, since = post_for(account), datetime.now(UTC) - LONG_AGO
    line.goes_wrong(account.network, "lost_answer")
    with pytest.raises(DeliveryUncertain):
        await line.open().submit(post, media, "studio-2")
    found = await line.open().find("studio-2", post, since)
    assert found is not None
    assert line.sent(account.network) == 1


async def test_a_request_that_never_arrived_is_not_found(line: Line, media: MediaSource) -> None:
    account = (await line.open().accounts())[0]
    post, since = post_for(account), datetime.now(UTC) - LONG_AGO
    line.goes_wrong(account.network, "lost")
    with pytest.raises(DeliveryUncertain):
        await line.open().submit(post, media, "studio-3")
    assert await line.open().find("studio-3", post, since) is None
    assert line.sent(account.network) == 0


@pytest.mark.parametrize(
    ("trouble", "error"),
    [("refused", DeliveryRefused), ("quota", QuotaReached), ("access", AccessLost)],
)
async def test_what_a_refusal_says(
    line: Line, media: MediaSource, trouble: Trouble, error: type[Exception]
) -> None:
    account = (await line.open().accounts())[0]
    line.goes_wrong(account.network, trouble)
    with pytest.raises(error):
        await line.open().submit(post_for(account), media, "studio-4")
    assert line.sent(account.network) == 0


async def test_it_says_when_the_post_may_leave(line: Line, media: MediaSource) -> None:
    """Nothing has left before `leaving`: a sending stopped earlier may be started over."""
    account = (await line.open().accounts())[0]
    seen: list[int] = []

    async def leaving() -> None:
        seen.append(line.sent(account.network))

    await line.open().submit(post_for(account), media, "studio-7", leaving)
    assert seen == [0]
    assert line.sent(account.network) == 1


async def test_a_post_of_another_sending_is_never_taken(line: Line, media: MediaSource) -> None:
    """The same words sent again a minute later: the first post is not the second one's."""
    account = (await line.open().accounts())[0]
    post, since = post_for(account), datetime.now(UTC) - LONG_AGO
    first = await line.open().submit(post, media, "studio-8")
    found = await line.open().find("studio-8", post, since, known=[])
    assert found is not None and found.ref == first.ref
    if not line.open().keyed:
        assert await line.open().find("studio-9", post, since, known=[first.ref]) is None


async def test_a_network_that_refuses_later_says_why(line: Line, media: MediaSource) -> None:
    account = (await line.open().accounts())[0]
    line.goes_wrong(account.network, "refused_later")
    sent = await line.open().submit(post_for(account), media, "studio-5")
    seen = [await line.open().status(sent.ref) for _ in range(3)][-1]
    assert (seen.state, seen.error) == ("failed", "refused")
    assert seen.said and seen.url is None


async def test_nothing_secret_in_what_was_said(line: Line, media: MediaSource) -> None:
    publisher = line.open()
    account = (await publisher.accounts())[0]
    await publisher.submit(post_for(account), media, "studio-6")
    said = repr(publisher.exchanges)
    assert "secret" not in said.lower() and "authorization" not in said.lower()
    assert "signature" not in said.lower()
