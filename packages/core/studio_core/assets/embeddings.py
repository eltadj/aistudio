"""Image embedders for identity (docs/plan.md, sections 4 and 15).

`ModalEmbedder` calls DINOv2 ViT-L/14 deployed on Modal (`infra/modal/embed.py`); it costs
GPU time, so once BudgetGuard exists (M3) it is only called through it. Tests use
`FakeEmbedder` (hard rule 1). Every vector is L2-normalised and has `EMBEDDING_DIM` values,
the size of `capsule_items.embedding`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from studio_core.config import EmbeddingConfig
from studio_core.errors import ProviderError, ProviderUnavailable
from studio_core.media.fingerprint import TEXT_KEY, png_text

EMBEDDING_DIM = 1024  # capsule_items.embedding vector(1024)


class ImageEmbedder(Protocol):
    model: str
    usd_per_image: float  # what one image costs, reserved through BudgetGuard

    async def embed(self, images: Sequence[bytes]) -> list[list[float]]:
        """One unit vector per image (PNG, JPEG or WebP bytes), in order."""
        ...


def normalize(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        raise ValueError("cannot normalise a zero vector")
    return [x / norm for x in vector]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(normalize(a), normalize(b), strict=True))


def _checked(vectors: Any, expected: int, model: str) -> list[list[float]]:
    if not isinstance(vectors, list) or len(vectors) != expected:
        raise ProviderError(f"{model} returned {type(vectors).__name__}, not {expected} vectors")
    out = []
    for v in vectors:
        if len(v) != EMBEDDING_DIM:
            raise ProviderError(f"{model} returned a {len(v)}-d vector, {EMBEDDING_DIM} expected")
        out.append(normalize([float(x) for x in v]))
    return out


class FakeEmbedder:
    """Deterministic vectors: the same bytes always give the same unit vector.

    `vectors` pins the vector of chosen images (by SHA-256 of their bytes) so that tests can
    control similarities; any other image gets a pseudo-random vector seeded by its hash.
    """

    def __init__(
        self,
        *,
        model: str = "fake-embedder",
        vectors: Mapping[str, Sequence[float]] | None = None,
        usd_per_image: float = 0.0,
    ) -> None:
        self.model = model
        self.usd_per_image = usd_per_image
        self.vectors = {k: normalize(v) for k, v in (vectors or {}).items()}
        self.calls: list[int] = []

    def vector_for(self, image: bytes) -> list[float]:
        sha = hashlib.sha256(image).hexdigest()
        if sha in self.vectors:
            return self.vectors[sha]
        rng = random.Random(sha)
        return normalize([rng.gauss(0.0, 1.0) for _ in range(EMBEDDING_DIM)])

    async def embed(self, images: Sequence[bytes]) -> list[list[float]]:
        self.calls.append(len(images))
        return [self.vector_for(image) for image in images]


class FingerprintEmbedder:
    """Identity for the fake back ends (docs/plan.md, section 19): a fake image is "of" the
    first identity reference it was made from (the `studio:fake` metadata of its PNG; a
    sketch used as keyframe or a style reference does not count), or whoever the image a
    clip opens on is of (`of`); any other image is of itself. Images of one identity get
    its base vector plus a little noise of their own (cosine ≈ 0.9 between them), images of
    different identities unrelated vectors (cosine ≈ 0): a sheet made from a concept scores
    high against that concept, another concept low."""

    NOISE = 0.35

    def __init__(self, *, model: str = "fake-fingerprint", usd_per_image: float = 0.0) -> None:
        self.model = model
        self.usd_per_image = usd_per_image
        self.calls: list[int] = []

    @staticmethod
    def identity(image: bytes) -> str:
        """sha256 of the image this one is of: its first identity reference, else itself.
        Metadata without roles counts every reference as identity."""
        try:
            meta = json.loads(png_text(image).get(TEXT_KEY, "{}"))
        except ValueError:
            meta = {}
        references = list(meta.get("references") or [])
        roles = meta.get("roles")
        if isinstance(roles, list):
            references = [
                r for r, role in zip(references, roles, strict=False) if role == "identity"
            ]
        if references:
            return str(references[0])
        return str(meta.get("of") or hashlib.sha256(image).hexdigest())

    @staticmethod
    def _gauss(seed: str) -> list[float]:
        rng = random.Random(seed)
        return normalize([rng.gauss(0.0, 1.0) for _ in range(EMBEDDING_DIM)])

    def vector_for(self, image: bytes) -> list[float]:
        base = self._gauss(f"identity:{self.identity(image)}")
        noise = self._gauss(f"image:{hashlib.sha256(image).hexdigest()}")
        return normalize([b + self.NOISE * n for b, n in zip(base, noise, strict=True)])

    async def embed(self, images: Sequence[bytes]) -> list[list[float]]:
        self.calls.append(len(images))
        return [self.vector_for(image) for image in images]


class ModalEmbedder:
    """DINOv2 on Modal, called in batches of `batch_size` images."""

    def __init__(
        self,
        config: EmbeddingConfig,
        *,
        token_id: str | None = None,
        token_secret: str | None = None,
    ) -> None:
        self.config = config
        self.model = config.model
        self.usd_per_image = config.usd_per_image
        self._credentials = (token_id, token_secret) if token_id and token_secret else None
        self._remote: Any = None

    def _embedder(self) -> Any:
        if self._remote is None:
            import modal

            client = (
                modal.Client.from_credentials(*self._credentials) if self._credentials else None
            )
            cls = modal.Cls.from_name(self.config.modal_app, self.config.modal_class, client=client)
            self._remote = cls(model_name=self.model)
        return self._remote

    async def embed(self, images: Sequence[bytes]) -> list[list[float]]:
        import modal.exception

        out: list[list[float]] = []
        size = self.config.batch_size
        for start in range(0, len(images), size):
            batch = list(images[start : start + size])
            try:
                vectors = await asyncio.wait_for(
                    self._embedder().embed.remote.aio(batch), timeout=self.config.timeout_s
                )
            except TimeoutError:
                raise ProviderUnavailable(
                    f"embedding timed out after {self.config.timeout_s:.0f}s",
                    provider="modal",
                    retryable=True,
                ) from None
            except modal.exception.NotFoundError as exc:
                raise ProviderError(
                    f"{self.config.modal_app}/{self.config.modal_class} is not deployed "
                    "(modal deploy infra/modal/embed.py)",
                    provider="modal",
                ) from exc
            except modal.exception.AuthError as exc:
                raise ProviderError("Modal refused the credentials", provider="modal") from exc
            except modal.exception.Error as exc:
                raise ProviderUnavailable(
                    f"Modal: {exc}", provider="modal", retryable=True
                ) from exc
            out.extend(_checked(vectors, len(batch), self.model))
        return out
