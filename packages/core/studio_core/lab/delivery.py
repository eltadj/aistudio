"""Where each reference of a generation goes in the provider's request (ST-16).

The request a launch would send is built before any estimate (`GenerationService.price`). Its
body says where every reference URL lands: `reference_image_urls[0]` of fal's
`reference-to-video`, `image_url` of `image-to-video`, `image_urls[1]` of Nano Banana 3. A
reference whose URL is nowhere in the body would never reach the model (the 422 the creator
met before ST-10): the composer says so before « Lancer ».
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from studio_core.providers.base import ProviderRequest, ResolvedReferences


@dataclass(frozen=True)
class DeliveredReference:
    tag: str
    asset_id: UUID
    sha256: str
    fields: list[str]  # JSON paths in the body; empty: the reference does not go


@dataclass(frozen=True)
class Delivery:
    endpoint: str | None
    references: list[DeliveredReference]

    @property
    def missing(self) -> list[DeliveredReference]:
        return [r for r in self.references if not r.fields]


def _paths(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Every string of the body with its path (`input.reference_image_urls[0]`)."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _paths(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _paths(item, f"{path}[{i}]")


def _field(path: str) -> str:
    """The provider's field: fal wraps its parameters in `input`."""
    return path.removeprefix("input.")


def delivery(request: ProviderRequest, refs: ResolvedReferences) -> Delivery:
    strings = list(_paths(request.body))
    endpoint = request.body.get("endpoint")
    return Delivery(
        endpoint=endpoint if isinstance(endpoint, str) else None,
        references=[
            DeliveredReference(
                tag=refs.tag(r),
                asset_id=r.item.asset_id,
                sha256=r.item.sha256,
                fields=[_field(p) for p, s in strings if s == r.url],
            )
            for r in refs.items
        ],
    )
