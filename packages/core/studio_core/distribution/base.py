"""What the studio asks of a service that publishes on the networks (docs/plan.md 12; ADR 0025).

One adapter per service, behind one contract, which shares nothing with the generators. An adapter
never decides anything: it checks (`check`, no call), sends (`submit`), looks for a post that may
have left (`find`), says what became of it (`status`) and takes it back while it can (`cancel`).

`submit` raises a `DeliveryError`; its class says what is known. After `DeliveryUncertain`, or a
process that stopped half-way, `find` is asked before anything is sent again. Only a service that
knows our keys (`keyed`) may then be asked the same thing twice; for the others, not found is not
proof enough, and a person decides.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol, get_args, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from studio_core.config import Shape

Network = Literal["tiktok", "instagram", "youtube", "facebook", "x"]
NETWORKS: tuple[Network, ...] = get_args(Network)
Format = Literal["short", "video", "reel"]
Visibility = Literal["public", "unlisted", "private", "draft"]
# `reconnect`: the network no longer accepts the service's access. `blocked`: the account is
# there, but nothing can be sent to it (suspended, or a profile the network lets nobody post to).
AccountState = Literal["connected", "reconnect", "blocked"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Account(_Frozen):
    """An account as the service lists it. Never a token: the service keeps them."""

    network: Network
    external_id: str  # the service's own id of it
    name: str
    url: str | None = None
    state: AccountState = "connected"
    said: str | None = None  # why it is not connected, in the service's words
    long_videos: bool | None = None  # YouTube: the channel is verified; None: nobody said


class FileFacts(_Frozen):
    """What a file is, read from the file itself."""

    sha256: str
    bytes: int = Field(gt=0)
    seconds: float = Field(gt=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    container: str
    video_codec: str | None = None
    audio_codec: str | None = None

    @property
    def shape(self) -> Shape:
        if self.width == self.height:
            return "square"
        return "vertical" if self.height > self.width else "horizontal"


class Post(_Frozen):
    """What goes to one account, word for word."""

    network: Network
    account: str  # `Account.external_id`
    format: Format
    title: str = ""
    text: str = ""
    tags: tuple[str, ...] = ()
    visibility: Visibility = "public"
    ai_generated: bool = True
    made_for_kids: bool | None = None  # YouTube asks; only a person answers
    thumbnail_at_s: float | None = Field(default=None, ge=0)  # the moment of the film it shows
    language: str = "fr"
    file: FileFacts


@dataclass(frozen=True)
class MediaSource:
    """The files on this machine, ready to be sent."""

    video: Path
    name: str
    thumbnail: Path | None = None


class Refusal(_Frozen):
    """Why a post cannot leave as it is, in the creator's words, and where to mend it."""

    code: str
    message: str
    field: Literal["account", "file", "title", "text", "tags", "visibility", "kids", "date"] = (
        "file"
    )


class Submission(_Frozen):
    """The service took the post. It is not published for all that."""

    ref: str
    url: str | None = None
    at: datetime | None = None


class Outcome(_Frozen):
    """What became of a post. `error` when it failed: `access`, `quota`, `refused` or `unknown`."""

    state: Literal["waiting", "processing", "published", "failed", "cancelled"]
    url: str | None = None
    at: datetime | None = None
    error: Literal["access", "quota", "refused", "unknown"] | None = None
    said: str | None = None  # the network's words

    @property
    def over(self) -> bool:
        return self.state in ("published", "failed", "cancelled")


class Message(_Frozen):
    """What a service told the studio by itself, its signature checked."""

    id: str
    kind: str
    ref: str | None = None  # the service's own id of the post
    key: str | None = None  # the key of the sending
    outcome: Outcome | None = None  # None: read the post again
    accounts: bool = False  # about an account: read their list again


class Quota(_Frozen):
    """How many requests the service still takes, as it last said."""

    left: int = Field(ge=0)
    limit: int = Field(gt=0)
    days: float | None = None  # the length of the period it counts on
    resets_in_s: float | None = None


@dataclass(frozen=True)
class Exchange:
    """One request and its answer, for the journal: never a key, never a signed address."""

    asked: str  # what for, in one word: accounts, upload, submit, find, status, cancel
    status: int | None  # HTTP; None: no answer
    request: Mapping[str, Any] = field(default_factory=dict)
    answer: Mapping[str, Any] = field(default_factory=dict)
    quota: Quota | None = None


# Called right before the request that publishes: from then on, the post may have left.
Leaving = Callable[[], Awaitable[None]]


@runtime_checkable
class Publisher(Protocol):
    """A service, spoken to for one task: `exchanges` is what was said during it."""

    provider: str

    @property
    def keyed(self) -> bool:
        """The same key twice makes one post."""
        ...

    @property
    def exchanges(self) -> list[Exchange]: ...

    def check(self, post: Post, account: Account) -> list[Refusal]:
        """What would be refused; no call."""
        ...

    async def accounts(self) -> list[Account]: ...

    async def submit(
        self, post: Post, media: MediaSource, key: str, leaving: Leaving | None = None
    ) -> Submission:
        """Send the files, say that it is `leaving`, then ask for the post to be published now.
        `key` is the same for every try of the same sending."""
        ...

    async def find(
        self, key: str, post: Post, since: datetime, known: Collection[str] = ()
    ) -> Submission | None:
        """The post of this sending if the service has it, `since` when it may have left. Never one
        of `known`, which other sendings made."""
        ...

    async def status(self, ref: str) -> Outcome: ...

    async def cancel(self, ref: str) -> bool:
        """Take it back if it is not on the network yet; False: too late."""
        ...
