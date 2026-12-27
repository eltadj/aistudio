"""What the console reads and sends about the distribution (ADR 0025)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from services.api.schemas import AssetOut
from studio_core.config import DistributionConfig
from studio_core.db import models
from studio_core.distribution.accounts import ServiceView
from studio_core.distribution.base import Network, Visibility
from studio_core.distribution.files import SentFile, VideoKey
from studio_core.distribution.publications import WAITING, Card, PostSettings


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


# ------------------------------------------------------------------ what leaves (D-07)
PublicationState = Literal[
    "draft", "scheduled", "sending", "sent", "published", "failed", "attention", "cancelled"
]


class SentFileOut(BaseModel):
    """A video of the episode a card can send."""

    key: VideoKey
    label: str
    asset: AssetOut | None = Field(description="None: it can be made and is not yet (16:9)")
    making: bool

    @classmethod
    def of(cls, file: SentFile, *, making: bool = False) -> SentFileOut:
        asset = AssetOut.of(file.asset) if file.asset else None
        return cls(key=file.key, label=file.label, asset=asset, making=making and asset is None)


class RefusalOut(BaseModel):
    code: str
    message: str
    field: Literal["account", "file", "title", "text", "tags", "visibility", "kids", "date"]


class PublicationProblemOut(BaseModel):
    """Why a post stopped, or waits longer than it should."""

    error: str = Field(
        description="late, changed, key, access, quota, down, check, duplicate, refused, "
        "uncertain, silent, studio, withdrawn or unknown"
    )
    message: str | None = Field(description="Already worded for the creator")
    said: str | None = Field(description="The service's words, for the technical details")
    again_at: datetime | None = Field(description="It is tried again by itself at this hour")


class PublicationOut(BaseModel):
    """A card: one exact file for one account, and what became of it."""

    id: UUID
    episode_id: UUID
    account: AccountOut
    network: Network
    file_key: str
    file: AssetOut
    format: str = Field(description="What the network makes of this file: Short, Reel…")
    title: str
    body: str
    tags: list[str]
    visibility: Visibility
    ai_generated: bool
    made_for_kids: bool | None
    thumbnail: AssetOut | None
    thumbnail_at_s: float | None
    due_at: datetime | None
    state: PublicationState
    round: int = Field(description="Above 1: this file was already sent to this account")
    refusals: list[RefusalOut] = Field(description="What must be mended before it can leave")
    fingerprint: str = Field(description="Of all that is confirmed; sent back with « Diffuser »")
    confirmed_by: str | None
    confirmed_at: datetime | None
    sent_at: datetime | None
    published_at: datetime | None
    url: str | None
    problem: PublicationProblemOut | None
    cancellable: bool = Field(description="It can still be taken back")

    @classmethod
    def of(cls, card: Card, config: DistributionConfig) -> PublicationOut:
        row, settings = card.row, PostSettings.model_validate(card.row.settings)
        problem = row.problem or {}
        return cls(
            id=row.id,
            episode_id=row.episode_id,
            account=AccountOut.of(card.account),
            network=card.post.network,
            file_key=row.file_key,
            file=AssetOut.of(card.file),
            format=config.networks[card.post.network].formats[card.post.format].label,
            title=row.title,
            body=row.body,
            tags=list(settings.tags),
            visibility=settings.visibility,
            ai_generated=settings.ai_generated,
            made_for_kids=settings.made_for_kids,
            thumbnail=AssetOut.of(card.thumbnail) if card.thumbnail else None,
            thumbnail_at_s=settings.thumbnail_at_s,
            due_at=row.due_at,
            state=row.state,
            round=row.round,
            refusals=[RefusalOut(**r.model_dump()) for r in card.refusals],
            fingerprint=card.fingerprint,
            confirmed_by=row.confirmed_by,
            confirmed_at=row.confirmed_at,
            sent_at=row.sent_at,
            published_at=row.published_at,
            url=row.url,
            problem=PublicationProblemOut(
                error=problem["error"],
                message=problem.get("message"),
                said=problem.get("said"),
                again_at=problem.get("again_at"),
            )
            if problem.get("error")
            else None,
            cancellable=row.state in WAITING,
        )


class EpisodeDistributionOut(BaseModel):
    """Everything about sending an episode. Empty until it is published."""

    files: list[SentFileOut]
    cards: list[PublicationOut] = Field(description="In the order of the networks")
    without: list[AccountOut] = Field(description="Connected accounts that have no card")


class NewCardIn(_In):
    account_id: UUID
    file_key: VideoKey = "direct"
    again: bool = Field(
        default=False, description="This file already went to this account, and goes again"
    )


class ConfirmedCardIn(_In):
    id: UUID
    fingerprint: str = Field(min_length=64, max_length=64)


class SendIn(_In):
    """« Diffuser »: the cards exactly as they were read."""

    cards: list[ConfirmedCardIn] = Field(min_length=1)


class ResolveIn(_In):
    """What a person saw on the network."""

    online: bool
    url: str | None = Field(default=None, max_length=2000, pattern=r"^https?://")


class WriteTextsIn(_In):
    cards: list[UUID] | None = Field(default=None, description="None: all those that can be")
    confirm_usd: float | None = Field(default=None, ge=0)


class PublicationEventOut(BaseModel):
    """A line of the journal of a post."""

    at: datetime
    kind: Literal["decision", "exchange", "message", "state"]
    actor: str
    data: dict[str, Any]
