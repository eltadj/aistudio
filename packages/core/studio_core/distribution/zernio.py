"""Zernio: YouTube and Facebook (D-04, ADR 0025). API v2, read on 27 December 2026.

A file goes to its storage in three steps (`media/uploads`, the bytes, `complete`), then one post
publishes it on one account. `Idempotency-Key` and `externalId` both carry the key of the sending:
the same request gives the same post for a day, and the post is found by its key after that.
Results come by signed messages (`signed.py`, `message_of`) and by reading the post again."""

from __future__ import annotations

import asyncio
from collections.abc import Collection, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, NoReturn

import httpx
from pydantic import AwareDatetime, SecretStr, TypeAdapter, ValidationError

from studio_core.config import DistributionConfig
from studio_core.distribution.base import (
    Account,
    AccountState,
    Exchange,
    Leaving,
    MediaSource,
    Message,
    Network,
    Outcome,
    Post,
    Refusal,
    Submission,
)
from studio_core.distribution.rules import refusals, served_by
from studio_core.distribution.wire import SAID, Wire, object_of, pieces, seconds_of, size_of
from studio_core.errors import (
    AccessLost,
    DeliveryRefused,
    DeliveryUnavailable,
    DeliveryUncertain,
    QuotaReached,
)

PROVIDER = "zernio"
ACCOUNT_CODES = {
    "account_disconnected",
    "account_parked",
    "account_reconnect_required",
    "account_restricted",
    "account_scope_missing",
    "reconnect_required",
}
KEY_CODES = {"invalid_credentials", "insufficient_permissions"}
THERE_ALREADY = {"duplicate_content", "idempotency_key_reused"}
# What the network said of a post that failed (`error.category`).
CATEGORIES: Mapping[str, str] = {
    "auth_expired": "access",
    "account_issue": "access",
    "platform_rate_limit": "quota",
    "quota_exhausted": "quota",
    "user_content": "refused",
    "user_abuse": "refused",
    "platform_rejected": "refused",
}
LEGS: Mapping[str, str] = {
    "pending": "waiting",
    "processing": "processing",
    "uploading": "processing",
    "published": "published",
    "failed": "failed",
    "cancelled": "cancelled",
}
_WHEN: TypeAdapter[datetime] = TypeAdapter(AwareDatetime)


def _when(value: Any) -> datetime | None:
    try:
        return _WHEN.validate_python(value) if value else None
    except ValidationError:
        return None


def _error(body: Mapping[str, Any]) -> dict[str, Any]:
    found = body.get("error")
    return found if isinstance(found, dict) else {}


def _words(error: Mapping[str, Any]) -> str:
    issues = [str(i.get("message")) for i in error.get("issues") or [] if isinstance(i, dict)]
    said = " · ".join([str(error.get("message") or error.get("code") or ""), *issues[:3]])
    return said.strip(" ·")[:SAID]


def outcome_of(post: Mapping[str, Any]) -> Outcome:
    """What became of a post of ours, which has one destination."""
    legs = post.get("platforms") or []
    leg: Mapping[str, Any] = legs[0] if legs and isinstance(legs[0], dict) else {}
    state = LEGS.get(str(leg.get("status") or post.get("status")), "waiting")
    error = leg.get("error")
    error = error if isinstance(error, dict) else {}
    held = leg.get("hold") or leg.get("deferral")  # by the account, or by a limit of the network
    if state == "failed":
        why = CATEGORIES.get(str(error.get("category")), "unknown")
        return Outcome.model_validate(
            {"state": state, "error": why, "said": _words(error) or None, "at": None}
        )
    return Outcome.model_validate(
        {
            "state": state,
            "url": leg.get("platformPostUrl") or None,
            "at": _when(leg.get("publishedAt")) if state == "published" else None,
            "said": str(held.get("reason") or "held")[:SAID] if isinstance(held, dict) else None,
        }
    )


def message_of(body: Mapping[str, Any]) -> Message:
    """What a signed message says, once its signature was checked."""
    data = body.get("data")
    found = data.get("object") if isinstance(data, dict) else None
    post = found if isinstance(found, dict) else {}
    kind = str(body.get("type") or "")
    about_post = kind.startswith("post.")
    return Message(
        id=str(body.get("id") or ""),
        kind=kind,
        ref=str(post["id"]) if about_post and post.get("id") else None,
        key=str(post["externalId"]) if about_post and post.get("externalId") else None,
        # A message too long for the service comes cut: the post is then read again.
        outcome=outcome_of(post) if about_post and post.get("platforms") else None,
        accounts=kind.startswith("account."),
    )


class ZernioPublisher:
    provider = PROVIDER
    keyed = True

    def __init__(
        self,
        config: DistributionConfig,
        key: SecretStr,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self.wire = Wire(config.providers[PROVIDER], key, transport)

    @property
    def exchanges(self) -> list[Exchange]:
        return self.wire.exchanges

    def check(self, post: Post, account: Account) -> list[Refusal]:
        return refusals(post, account, self.config)

    # ------------------------------------------------------------ accounts

    async def accounts(self) -> list[Account]:
        found: list[Account] = []
        cursor: str | None = None
        names = served_by(self.config, PROVIDER)
        while True:
            params: dict[str, str | int] = {"platforms": ",".join(names), "limit": 100}
            if cursor:
                params["cursor"] = cursor
            body = await self._json("accounts", "GET", "/accounts", params=params)
            rows = [r for r in body.get("data") or [] if isinstance(r, dict)]
            found += [self._account(r) for r in rows if r.get("platform") in names]
            page = body.get("pagination") or {}
            cursor = page.get("nextCursor") if page.get("hasMore") else None
            if not cursor:
                return found

    def _account(self, row: Mapping[str, Any]) -> Account:
        network: Network = row["platform"]
        state: AccountState = "connected"
        said = None
        if row.get("status") == "disconnected" or row.get("needsReconnection"):
            state = "reconnect"
            said = str(row.get("disconnectReason") or "needsReconnection")
        elif row.get("status") == "parked":
            state, said = "blocked", "parked"
        elif row.get("platformStatus") == "restricted":
            state, said = "blocked", "restricted"
        elif row.get("isActive") is False or row.get("isEnabled") is False:
            state, said = "blocked", "not enabled for posting"
        long_videos = row.get("youtubeLongUploadsStatus")
        return Account(
            network=network,
            external_id=str(row["id"]),
            name=str(row.get("displayName") or row.get("username") or row["id"]),
            url=row.get("profileUrl") or None,
            state=state,
            said=said,
            long_videos=None if long_videos is None else long_videos == "allowed",
        )

    # ------------------------------------------------------------ sending

    async def submit(
        self, post: Post, media: MediaSource, key: str, leaving: Leaving | None = None
    ) -> Submission:
        video = await self._upload(media.video, media.name, "video/mp4", f"{key}-video")
        image = None
        if media.thumbnail is not None:
            image = await self._upload(
                media.thumbnail, media.thumbnail.name, "image/jpeg", f"{key}-image"
            )
        if leaving is not None:
            await leaving()
        try:
            body = await self._json(
                "submit",
                "POST",
                "/posts",
                may_leave=True,
                headers={"Idempotency-Key": key},
                json=self.body(post, key, video, image),
            )
        except _ThereAlready as exc:
            # The key or the content was seen before: ours if it carries our key.
            ours = await self._by_key(key, post)
            if ours is None:
                raise DeliveryRefused(exc.detail, reason="duplicate") from exc
            return ours
        return self._submission(body)

    def body(self, post: Post, key: str, video: str, image: str | None) -> dict[str, Any]:
        item = {"type": "video", "url": video, **({"thumbnail": image} if image else {})}
        options: dict[str, Any]
        if post.network == "youtube":
            options = {
                "title": post.title,
                "visibility": post.visibility,
                "madeForKids": bool(post.made_for_kids),
                "containsSyntheticMedia": post.ai_generated,
                "categoryId": self.config.networks[post.network].category,
                "defaultLanguage": post.language,
                "defaultAudioLanguage": post.language,
                "tags": list(post.tags),
            }
        else:
            options = {"isAiGenerated": post.ai_generated}
            if post.format == "reel":
                options["contentType"] = "reel"
            if post.visibility == "draft":
                options["draft"] = True
        return {
            **({"content": post.text} if post.text else {}),
            "mediaItems": [item],
            "platforms": [
                {
                    "platform": post.network,
                    "accountId": post.account,
                    "platformOptions": {k: v for k, v in options.items() if v not in (None, [])},
                }
            ],
            "publishNow": True,
            "externalId": key,
        }

    async def _upload(self, path: Path, name: str, kind: str, key: str) -> str:
        """The bytes in the service's storage; asked again with the same key, the same place."""
        size = await asyncio.to_thread(size_of, path)
        asked = {"filename": name, "contentType": kind, "size": size}
        place = await self._json(
            "upload", "POST", "/media/uploads", headers={"Idempotency-Key": key}, json=asked
        )
        if place.get("status") == "completed":
            return str(place["url"])
        # The address is signed: it is worth a key, so it is written nowhere.
        put = await self.wire.ask(
            "upload",
            "PUT",
            str(place["uploadUrl"]),
            noted=asked,
            with_key=False,
            headers={"Content-Type": kind, "Content-Length": str(size)},
            content=pieces(path, 0, size),
            timeout_s=self.wire.service.upload_timeout_s,
        )
        self.wire.note("upload", put.status_code, asked)
        if put.status_code >= 400:
            raise DeliveryUnavailable(f"Zernio's storage did not take the file ({put.status_code})")
        done = await self._json("upload", "POST", f"/media/uploads/{place['id']}/complete")
        return str(done.get("url") or place["url"])

    def _submission(self, post: Mapping[str, Any]) -> Submission:
        outcome = outcome_of(post)
        return Submission(ref=str(post["id"]), url=outcome.url, at=_when(post.get("createdAt")))

    async def find(
        self, key: str, post: Post, since: datetime, known: Collection[str] = ()
    ) -> Submission | None:
        return await self._by_key(key, post)

    async def _by_key(self, key: str, post: Post) -> Submission | None:
        body = await self._json(
            "find",
            "GET",
            "/posts",
            params={
                "externalId": key,
                "accountId": post.account,
                "sort": "created-desc",
                "limit": 5,
            },
        )
        rows = [r for r in body.get("data") or [] if isinstance(r, dict)]
        ours = next((r for r in rows if r.get("externalId") == key), None)
        return self._submission(ours) if ours else None

    # ------------------------------------------------------------ after

    async def status(self, ref: str) -> Outcome:
        try:
            return outcome_of(await self._json("status", "GET", f"/posts/{ref}"))
        except _Gone:
            # Only a post that never reached its network can be deleted at Zernio.
            return Outcome(state="cancelled", said="The post is no longer at Zernio")

    async def cancel(self, ref: str) -> bool:
        """Only while its turn has not come: a post being sent may still go out."""
        now = await self.status(ref)
        if now.state != "waiting":
            return now.state == "cancelled"
        try:
            await self._json("cancel", "DELETE", f"/posts/{ref}")
        except _Gone:
            return True
        except DeliveryRefused:
            return False
        return True

    # ------------------------------------------------------------ one request

    async def _json(
        self,
        asked: str,
        method: str,
        path: str,
        *,
        may_leave: bool = False,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str | int] | None = None,
        json: Any = None,
    ) -> dict[str, Any]:
        noted = {"path": path, **(json or params or {})}
        if asked == "submit":
            noted["mediaItems"] = [i["type"] for i in json["mediaItems"]]
        response = await self.wire.ask(
            asked,
            method,
            f"{self.wire.service.base_url}{path}",
            noted=noted,
            may_leave=may_leave,
            headers=headers,
            params=params,
            json=json,
        )
        body = object_of(response)
        if response.status_code < 400:
            kept: dict[str, Any] = {k: v for k, v in body.items() if k in ("id", "status")}
            if isinstance(body.get("data"), list):
                kept["found"] = len(body["data"])
            if body.get("warnings"):
                kept["warnings"] = body["warnings"]
            self.wire.note(asked, response.status_code, noted, kept)
            return body
        error = _error(body)
        kept = {k: v for k, v in error.items() if v and k in ("code", "message", "requestId")}
        self.wire.note(asked, response.status_code, noted, kept)
        self._refuse(response, error, may_leave)

    def _refuse(
        self, response: httpx.Response, error: Mapping[str, Any], may_leave: bool
    ) -> NoReturn:
        """What an error means for the post: see each class of `studio_core/errors.py`."""
        status, code = response.status_code, str(error.get("code") or "")
        said = _words(error) or f"HTTP {status}"
        wait = seconds_of(response.headers.get("Retry-After"))
        if code == "idempotency_conflict":
            raise DeliveryUncertain(said, retry_after_s=wait)
        if code in THERE_ALREADY:
            raise _ThereAlready(said)
        if code in ACCOUNT_CODES:
            raise AccessLost(said, whose="account")
        if code in KEY_CODES or status == 401:
            raise AccessLost(said, whose="key")
        if status == 429 or code == "rate_limited":
            raise QuotaReached(said, **({"retry_after_s": wait} if wait else {}))
        if status == 404:
            raise _Gone(said)
        if status >= 500:
            if may_leave:  # « the write may have completed »
                raise DeliveryUncertain(said)
            raise DeliveryUnavailable(said)
        raise DeliveryRefused(said, **({"reason": code} if code else {}))


class _ThereAlready(DeliveryRefused):
    """The service has seen this key, or this content for this account today."""


class _Gone(DeliveryRefused):
    """The service knows nothing by that name."""
