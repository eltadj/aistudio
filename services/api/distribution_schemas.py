"""What the console reads and sends about the distribution (ADR 0025)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studio_core.config import DistributionConfig
from studio_core.db import models
from studio_core.distribution.accounts import ServiceView
from studio_core.distribution.base import Network, Visibility


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuotaOut(BaseModel):
    left: int
    limit: int
    days: float | None = Field(description="The length of the period it counts on")


class ServiceOut(BaseModel):
    """A service that publishes: Buffer, Zernio."""

    id: str
    label: str
    site: str = Field(description="Where its accounts are connected and disconnected")
    networks: list[Network]
    ready: bool = Field(description="The studio has its key")
    played: bool = Field(description="Nothing really leaves: a test, a laptop")
    checked_at: datetime | None
    problem: Literal["key", "down"] | None = Field(
        description="`key`: it refuses the studio's key; `down`: it did not answer"
    )
    said: str | None = Field(description="Its own words, for the technical details")
    quota: QuotaOut | None = Field(description="Requests it still takes, as it last said")

    @classmethod
    def of(cls, v: ServiceView) -> ServiceOut:
        return cls(
            id=v.provider,
            label=v.label,
            site=v.site,
            networks=list(v.networks),
            ready=v.ready,
            played=v.played,
            checked_at=v.checked_at,
            problem=v.problem if v.problem in ("key", "down") else None,
            said=v.said,
            quota=QuotaOut(**v.quota.model_dump(include={"left", "limit", "days"}))
            if v.quota
            else None,
        )


class AccountOut(BaseModel):
    """An account of a network, as its service lists it."""

    id: UUID
    network: Network
    service: str
    name: str
    url: str | None
    state: Literal["connected", "reconnect", "blocked", "gone"]
    said: str | None = Field(description="Why it is not connected, in the service's words")
    checked_at: datetime

    @classmethod
    def of(cls, row: models.DistributionAccount) -> AccountOut:
        return cls(
            id=row.id,
            network=row.network,
            service=row.provider,
            name=row.name,
            url=row.url,
            state=row.state,
            said=row.detail.get("said"),
            checked_at=row.checked_at,
        )


class NetworkOut(BaseModel):
    """What a network takes: the limits the screens show before anything is asked."""

    id: Network
    label: str
    service: str
    title: int = Field(description="Characters of the title; 0: it has none")
    text: int
    tags: int = Field(description="Characters of all the tags together; 0: it takes none")
    visibilities: list[Visibility]
    thumbnail: Literal["image", "moment", "none"]
    asks_kids: bool
    notes: list[str]


class DistributionOut(BaseModel):
    services: list[ServiceOut]
    networks: list[NetworkOut]
    accounts: list[AccountOut]


class CheckIn(_In):
    service: str | None = Field(default=None, description="None: all of them")


def networks_of(config: DistributionConfig) -> list[NetworkOut]:
    return [
        NetworkOut(
            id=name,
            label=n.label,
            service=n.provider,
            title=n.title,
            text=n.text,
            tags=n.tags,
            visibilities=list(n.visibilities),
            thumbnail=n.thumbnail,
            asks_kids=n.asks_kids,
            notes=list(n.notes),
        )
        for name, n in config.networks.items()
    ]
