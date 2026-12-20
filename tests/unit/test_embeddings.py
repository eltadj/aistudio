"""M2-04: embedders and angles (no network: Modal is replaced by a fake class)."""

from __future__ import annotations

import asyncio
import hashlib
import math
from typing import Any

import modal
import modal.exception
import pytest

from studio_core.assets import (
    CAPSULE_ROLES,
    EMBEDDING_DIM,
    FakeEmbedder,
    ModalEmbedder,
    yaw_distance,
)
from studio_core.assets.embeddings import cosine
from studio_core.config import EmbeddingConfig, load_embedding_config
from studio_core.errors import ProviderError, ProviderUnavailable
from tests.conftest import ROOT

CONFIG = EmbeddingConfig(
    model="facebook/dinov2-large",
    modal_app="studio-embed",
    modal_class="DinoEmbedder",
    batch_size=2,
    timeout_s=5,
    usd_per_image=0.0005,
    roles=("anchor", "view"),
)


@pytest.mark.parametrize(
    ("a", "b", "d"),
    [(0, 0, 0), (0, 90, 90), (170, -170, 20), (-135, 225, 0), (0, 180, 180), (10, 350, 20)],
)
def test_yaw_distance(a: int, b: int, d: int) -> None:
    assert yaw_distance(a, b) == d == yaw_distance(b, a)


def test_config_file() -> None:
    config = load_embedding_config(ROOT / "config")
    assert config.model and config.batch_size > 0
    assert set(config.roles) <= set(CAPSULE_ROLES)


async def test_fake_embedder_is_deterministic_and_normalised() -> None:
    fake = FakeEmbedder()
    a, b, a2 = await fake.embed([b"front", b"side", b"front"])
    assert a == a2 and a != b
    assert len(a) == EMBEDDING_DIM and math.isclose(sum(x * x for x in a), 1.0)
    assert abs(cosine(a, b)) < 0.2  # random directions in 1024-d are nearly orthogonal
    pinned = FakeEmbedder(vectors={hashlib.sha256(b"front").hexdigest(): [3.0] + [0.0] * 1023})
    assert (await pinned.embed([b"front"]))[0][:2] == [1.0, 0.0]
    assert fake.calls == [3]


class FakeRemote:
    """Stands in for `modal.Cls.from_name(...)(model_name=...)`."""

    def __init__(self, behaviour: Any = None) -> None:
        self.batches: list[int] = []
        self.model_name: str | None = None
        self.behaviour = behaviour
        remote = self

        class Method:
            class remote:  # noqa: N801 - mirrors Modal's `.remote.aio`
                @staticmethod
                async def aio(images: list[bytes]) -> Any:
                    remote.batches.append(len(images))
                    if remote.behaviour is not None:
                        return await remote.behaviour(images)
                    return [[2.0] + [0.0] * (EMBEDDING_DIM - 1) for _ in images]

        self.embed = Method


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> FakeRemote:
    fake = FakeRemote()
    seen: dict[str, Any] = {}

    def from_name(app: str, name: str, **kwargs: Any) -> Any:
        seen.update(app=app, name=name, **kwargs)

        def construct(**params: Any) -> FakeRemote:
            fake.model_name = params["model_name"]
            return fake

        return construct

    monkeypatch.setattr(modal.Cls, "from_name", staticmethod(from_name))
    fake.seen = seen  # type: ignore[attr-defined]
    return fake


async def test_modal_embedder_batches_and_normalises(remote: FakeRemote) -> None:
    vectors = await ModalEmbedder(CONFIG).embed([b"1", b"2", b"3", b"4", b"5"])
    assert remote.batches == [2, 2, 1]
    assert remote.model_name == "facebook/dinov2-large"
    assert remote.seen["app"] == "studio-embed" and remote.seen["name"] == "DinoEmbedder"  # type: ignore[attr-defined]
    assert len(vectors) == 5 and vectors[0][0] == 1.0


async def test_modal_embedder_errors(remote: FakeRemote) -> None:
    async def wrong_size(images: list[bytes]) -> Any:
        return [[1.0] * 768 for _ in images]

    async def not_deployed(images: list[bytes]) -> Any:
        raise modal.exception.NotFoundError("app not found")

    async def outage(images: list[bytes]) -> Any:
        raise modal.exception.InternalError("boom")

    async def slow(images: list[bytes]) -> Any:
        await asyncio.sleep(10)

    remote.behaviour = wrong_size
    with pytest.raises(ProviderError, match="768-d"):
        await ModalEmbedder(CONFIG).embed([b"x"])
    remote.behaviour = not_deployed
    with pytest.raises(ProviderError, match="modal deploy"):
        await ModalEmbedder(CONFIG).embed([b"x"])
    remote.behaviour = outage
    with pytest.raises(ProviderUnavailable) as err:
        await ModalEmbedder(CONFIG).embed([b"x"])
    assert err.value.is_retryable
    remote.behaviour = slow
    with pytest.raises(ProviderUnavailable, match="timed out"):
        await ModalEmbedder(CONFIG.model_copy(update={"timeout_s": 0.05})).embed([b"x"])
