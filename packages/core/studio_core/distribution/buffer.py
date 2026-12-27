"""Buffer: TikTok, Instagram and X (D-05, ADR 0025). GraphQL, read on 27 December 2026.

A file goes to Buffer's own storage (tus, whole or in parts), then `createPost` publishes it on one
channel. Buffer knows no key against duplicates (`keyed` is False): a post that may have left is
looked for among the latest of its channel, and never sent again by the studio alone. Nor does it
send messages: results are read all at once and shared for a while (`BufferMemory`), so that three
posts followed together cost the requests of one."""

from __future__ import annotations

import asyncio
import base64
import re
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import AwareDatetime, SecretStr, TypeAdapter, ValidationError

from studio_core.config import DistributionConfig
from studio_core.distribution.base import (
    Account,
    AccountState,
    Exchange,
    Leaving,
    MediaSource,
    Network,
    Outcome,
    Post,
    Quota,
    Refusal,
    Submission,
)
from studio_core.distribution.rules import refusals, served_by
from studio_core.distribution.wire import SAID, Wire, object_of, pieces, seconds_of, size_of
from studio_core.errors import (
    AccessLost,
    DeliveryError,
    DeliveryRefused,
    DeliveryUnavailable,
    DeliveryUncertain,
    QuotaReached,
)

PROVIDER = "buffer"
NETWORK_OF: Mapping[str, Network] = {
    "tiktok": "tiktok",
    "instagram": "instagram",
    "twitter": "x",
}
LATEST = 50  # posts read together
TOGETHER_DAYS = 4  # how far back: a network that says nothing is a person's after two

ORGANIZATIONS = "query Organizations { account { organizations { id name } } }"
CHANNELS = """query Channels($input: ChannelsInput!) {
  channels(input: $input) {
    id name displayName service type externalLink isDisconnected isLocked
  }
}"""
POST_FIELDS = """id channelId text status createdAt sentAt externalLink notificationStatus
      error { message rawError }"""
CREATE = f"""mutation CreatePost($input: CreatePostInput!) {{
  createPost(input: $input) {{
    __typename
    ... on PostActionSuccess {{ post {{ {POST_FIELDS} }} }}
    ... on MutationError {{ message }}
  }}
}}"""
POSTS = f"""query Posts($first: Int!, $input: PostsInput!) {{
  posts(first: $first, input: $input) {{ edges {{ node {{ {POST_FIELDS} }} }} }}
}}"""
ONE_POST = f"query Post($input: PostInput!) {{ post(input: $input) {{ {POST_FIELDS} }} }}"
DELETE = """mutation DeletePost($input: DeletePostInput!) {
  deletePost(input: $input) {
    __typename
    ... on DeletePostSuccess { id }
    ... on MutationError { message }
  }
}"""

# A refusal of Buffer is a sentence: these words say what to do about it.
ACCESS_WORDS = re.compile(r"reconnect|disconnect|re-?auth|authoriz|expired|token|permission", re.I)
QUOTA_WORDS = re.compile(r"limit|too many|quota|tomorrow", re.I)
_WHEN: TypeAdapter[datetime] = TypeAdapter(AwareDatetime)


def _when(value: Any) -> datetime | None:
    try:
        return _WHEN.validate_python(value) if value else None
    except ValidationError:
        return None


def _iso(at: datetime) -> str:
    return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _same(text: str) -> str:
    return " ".join(text.split())


def quota_of(headers: httpx.Headers) -> Quota | None:
    """What is left on the longest of the windows a key is counted on."""
    left: dict[str, tuple[float, float]] = {}
    policies: dict[str, tuple[float, float]] = {}
    for name, found, first in (("RateLimit", left, "r"), ("RateLimit-Policy", policies, "q")):
        second = "t" if first == "r" else "w"
        for window, values in re.findall(r'"([^"]+)"([^,]*)', ", ".join(headers.get_list(name))):
            numbers = dict(re.findall(r";\s*([a-z]+)=(\d+)", values))
            if first in numbers and second in numbers:
                found[window] = (float(numbers[first]), float(numbers[second]))
    known = [w for w in policies if w in left and policies[w][0] > 0]
    if not known:
        return None
    longest = max(known, key=lambda w: policies[w][1])
    (rest, resets), (limit, seconds) = left[longest], policies[longest]
    return Quota(left=max(int(rest), 0), limit=int(limit), days=seconds / 86400, resets_in_s=resets)


def outcome_of(post: Mapping[str, Any]) -> Outcome:
    status = str(post.get("status"))
    if status == "error":
        error = post.get("error")
        error = error if isinstance(error, dict) else {}
        said = str(error.get("message") or error.get("rawError") or "")[:SAID]
        why = "refused"
        if ACCESS_WORDS.search(said):
            why = "access"
        elif QUOTA_WORDS.search(said):
            why = "quota"
        return Outcome.model_validate({"state": "failed", "error": why, "said": said or None})
    if status == "sent":
        if post.get("notificationStatus") == "notified":
            # Sent to a phone, not to the network: the account only takes reminders.
            return Outcome(state="waiting", said="A reminder was sent to the phone")
        return Outcome(
            state="published",
            url=post.get("externalLink") or None,
            at=_when(post.get("sentAt")),
        )
    if status == "sending":
        return Outcome(state="processing")
    held = status in ("draft", "needs_approval")
    return Outcome(state="waiting", said=status if held else None)


@dataclass
class BufferMemory:
    """What the adapters of one process share: who holds each channel, and the latest results."""

    organizations: list[str] = field(default_factory=list)
    channels: dict[str, str] = field(default_factory=dict)  # channel → organization
    outcomes: dict[str, Outcome] = field(default_factory=dict)
    read_at: float | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class BufferPublisher:
    provider = PROVIDER
    keyed = False

    def __init__(
        self,
        config: DistributionConfig,
        key: SecretStr,
        memory: BufferMemory,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self.service = config.providers[PROVIDER]
        self.memory = memory
        self.wire = Wire(self.service, key, transport)

    @property
    def exchanges(self) -> list[Exchange]:
        return self.wire.exchanges

    def check(self, post: Post, account: Account) -> list[Refusal]:
        return refusals(post, account, self.config)

    # ------------------------------------------------------------ accounts

    async def accounts(self) -> list[Account]:
        found: list[Account] = []
        mine = served_by(self.config, PROVIDER)
        self.memory.organizations = []
        for organization in await self._organizations():
            wanted = {"organizationId": organization}
            data = await self._ask("accounts", CHANNELS, {"input": wanted})
            for channel in data.get("channels") or []:
                network = NETWORK_OF.get(str(channel.get("service")))
                if network in mine:
                    self.memory.channels[str(channel["id"])] = organization
                    found.append(self._account(network, channel))
        return found

    async def _organizations(self) -> list[str]:
        if not self.memory.organizations:
            data = await self._ask("accounts", ORGANIZATIONS, {})
            rows = (data.get("account") or {}).get("organizations") or []
            self.memory.organizations = [str(o["id"]) for o in rows]
        return self.memory.organizations

    def _account(self, network: Network, channel: Mapping[str, Any]) -> Account:
        state: AccountState = "connected"
        said = None
        if channel.get("isDisconnected"):
            state, said = "reconnect", "disconnected"
        elif channel.get("isLocked"):
            state, said = "blocked", "locked by the plan"
        elif network == "instagram" and channel.get("type") == "profile":
            state, said = "blocked", "a personal profile only takes reminders"
        return Account(
            network=network,
            external_id=str(channel["id"]),
            name=str(channel.get("name") or channel.get("displayName") or channel["id"]),
            url=channel.get("externalLink") or None,
            state=state,
            said=said,
        )

    async def _organization_of(self, channel: str) -> str:
        if channel not in self.memory.channels:
            await self.accounts()
        organization = self.memory.channels.get(channel)
        if organization is None:
            raise AccessLost("The channel is no longer at Buffer", whose="account")
        return organization

    # ------------------------------------------------------------ sending

    async def submit(
        self, post: Post, media: MediaSource, key: str, leaving: Leaving | None = None
    ) -> Submission:
        organization = await self._organization_of(post.account)
        asset = await self._upload(media.video, media.name, organization)
        if leaving is not None:
            await leaving()
        body = self.body(post, asset)
        data = await self._ask("submit", CREATE, {"input": body}, may_leave=True)
        made = data.get("createPost") or {}
        sent = made.get("post")
        if not isinstance(sent, dict):
            self._typed(made)
        self.memory.read_at = None  # what is shared does not hold this one yet
        return self._submission(sent)

    def body(self, post: Post, asset: str) -> dict[str, Any]:
        video: dict[str, Any] = {"id": asset}
        moment = self.config.networks[post.network].thumbnail == "moment"
        if moment and post.thumbnail_at_s is not None:
            video["metadata"] = {"thumbnailOffset": round(post.thumbnail_at_s * 1000)}
        ai = {"isAiGenerated": post.ai_generated}
        metadata: dict[str, Any] = {"twitter": ai}
        if post.network == "tiktok":
            metadata = {"tiktok": ai}
        elif post.network == "instagram":
            metadata = {"instagram": {"type": "reel", "shouldShareToFeed": True, **ai}}
        return {
            "channelId": post.account,
            "text": post.text,
            "schedulingType": "automatic",
            "mode": "shareNow",
            "assets": [{"video": video}],
            "metadata": metadata,
        }

    async def _upload(self, path: Path, name: str, organization: str) -> str:
        """The asset of a file at Buffer. One that no post takes is deleted there after a week."""
        size = await asyncio.to_thread(size_of, path)
        part = int(self.service.part_mb * 1_000_000)
        whole = size <= part
        facts = {"filename": name, "organizationId": organization}
        headers = {
            "Tus-Resumable": "1.0.0",
            "Upload-Length": str(size),
            "Upload-Metadata": ",".join(
                f"{k} {base64.b64encode(v.encode()).decode()}" for k, v in facts.items()
            ),
        }
        assert self.service.uploads_url is not None  # said by the configuration's own test
        home = self.service.uploads_url
        noted = {"filename": name, "size": size}
        if whole:
            headers |= {
                "Content-Type": "application/offset+octet-stream",
                "Content-Length": str(size),
            }
        content = pieces(path, 0, size) if whole else None
        answer = await self._send("POST", home, noted, headers, content)
        if not whole:
            place = urljoin(home, answer.headers.get("Location", ""))
            if urlsplit(place).netloc != urlsplit(home).netloc:
                raise DeliveryUnavailable("Buffer's storage gave an address that is not its own")
            for start in range(0, size, part):
                length = min(part, size - start)
                answer = await self._send(
                    "PATCH",
                    place,
                    {**noted, "from": start},
                    {
                        "Tus-Resumable": "1.0.0",
                        "Content-Type": "application/offset+octet-stream",
                        "Content-Length": str(length),
                        "Upload-Offset": str(start),
                    },
                    pieces(path, start, length),
                )
        asset = object_of(answer)
        if not asset.get("id"):
            raise DeliveryUnavailable("Buffer's storage did not say where the file is")
        return str(asset["id"])

    async def _send(
        self,
        method: str,
        url: str,
        noted: Mapping[str, Any],
        headers: Mapping[str, str],
        content: Any,
    ) -> httpx.Response:
        answer = await self.wire.ask(
            "upload",
            method,
            url,
            noted=noted,
            headers=headers,
            content=content,
            timeout_s=self.service.upload_timeout_s,
        )
        body = object_of(answer)
        kept = {k: v for k, v in body.items() if k in ("id", "status", "error", "requiredScopes")}
        self.wire.note("upload", answer.status_code, noted, kept)
        status = answer.status_code
        if status < 400:
            return answer
        said = str(body.get("error") or body.get("message") or answer.text or f"HTTP {status}")
        said = said[:SAID]
        if status in (401, 403):
            raise AccessLost(said, whose="key")
        if status == 429:
            self._full(said, seconds_of(answer.headers.get("Retry-After")))
        if status >= 500 or status in (404, 409, 410):  # an upload begun elsewhere: start over
            raise DeliveryUnavailable(said)
        raise DeliveryRefused(said, reason=f"upload_{status}")

    def _submission(self, post: Mapping[str, Any]) -> Submission:
        return Submission(
            ref=str(post["id"]),
            url=post.get("externalLink") or None,
            at=_when(post.get("createdAt")),
        )

    async def find(
        self, key: str, post: Post, since: datetime, known: Collection[str] = ()
    ) -> Submission | None:
        """The latest post of this channel with these words, unless another sending has it."""
        organization = await self._organization_of(post.account)
        rows = await self._latest(
            "find",
            {
                "organizationId": organization,
                "filter": {"channelIds": [post.account], "createdAt": {"start": _iso(since)}},
            },
        )
        ours = [r for r in rows if r.get("channelId") == post.account and r["id"] not in known]
        found = next((r for r in ours if _same(str(r.get("text"))) == _same(post.text)), None)
        return self._submission(found) if found else None

    # ------------------------------------------------------------ after

    async def status(self, ref: str) -> Outcome:
        """Read with all the others, unless somebody just did; alone when it is not there."""
        memory = self.memory
        async with memory.lock:
            fresh = (
                memory.read_at is not None
                and time.monotonic() - memory.read_at < self.service.together_s
            )
            if not fresh:
                await self._read_together()
            if (shared := memory.outcomes.get(ref)) is not None:
                return shared
        try:
            data = await self._ask("status", ONE_POST, {"input": {"id": ref}})
        except _Gone:
            # Buffer keeps two years of what it sent: only a post taken back is not there.
            return Outcome(state="cancelled", said="The post is no longer at Buffer")
        return outcome_of(data.get("post") or {})

    async def _read_together(self) -> None:
        found: dict[str, Outcome] = {}
        since = datetime.now().astimezone() - timedelta(days=TOGETHER_DAYS)
        for organization in await self._organizations():
            rows = await self._latest(
                "status",
                {
                    "organizationId": organization,
                    "filter": {"createdAt": {"start": _iso(since)}},
                },
            )
            found |= {str(r["id"]): outcome_of(r) for r in rows}
        self.memory.outcomes = found
        self.memory.read_at = time.monotonic()

    async def _latest(self, asked: str, wanted: dict[str, Any]) -> list[dict[str, Any]]:
        sort = [{"field": "createdAt", "direction": "desc"}]
        data = await self._ask(asked, POSTS, {"first": LATEST, "input": {**wanted, "sort": sort}})
        edges = (data.get("posts") or {}).get("edges") or []
        return [e["node"] for e in edges if isinstance(e, dict) and isinstance(e.get("node"), dict)]

    async def cancel(self, ref: str) -> bool:
        self.memory.read_at = None
        now = await self.status(ref)
        if now.state != "waiting":
            return now.state == "cancelled"
        self.memory.read_at = None
        data = await self._ask("cancel", DELETE, {"input": {"id": ref}})
        return (data.get("deletePost") or {}).get("__typename") == "DeletePostSuccess"

    # ------------------------------------------------------------ one request

    async def _ask(
        self, asked: str, query: str, variables: Mapping[str, Any], *, may_leave: bool = False
    ) -> dict[str, Any]:
        response = await self.wire.ask(
            asked,
            "POST",
            self.service.base_url,
            noted=variables,
            may_leave=may_leave,
            json={"query": query, "variables": variables},
        )
        body = object_of(response)
        errors = [e for e in body.get("errors") or [] if isinstance(e, dict)]
        data = body.get("data")
        data = data if isinstance(data, dict) else {}
        kept: dict[str, Any] = {}
        if errors:
            kept["errors"] = [_system(e) for e in errors[:3]]
        for name in ("createPost", "deletePost"):
            if isinstance(data.get(name), dict):
                made = data[name]
                post = made.get("post") or {}
                kept |= {k: made[k] for k in ("__typename", "message", "id") if made.get(k)}
                kept |= {k: post[k] for k in ("id", "status") if post.get(k)}
        self.wire.note(asked, response.status_code, variables, kept, quota_of(response.headers))
        if response.status_code >= 400 or (errors and not any(data.values())):
            self._refuse(response, errors, may_leave)
        return data

    def _refuse(
        self, response: httpx.Response, errors: list[dict[str, Any]], may_leave: bool
    ) -> NoReturn:
        status = response.status_code
        said, code = f"HTTP {status}", ""
        extensions: Mapping[str, Any] = {}
        if errors:
            said = str(errors[0].get("message") or said)[:SAID]
            found = errors[0].get("extensions")
            extensions = found if isinstance(found, dict) else {}
            code = str(extensions.get("code") or "")
        if status == 429 or code == "RATE_LIMIT_EXCEEDED":
            wait = seconds_of(response.headers.get("Retry-After"))
            self._full(said, wait or seconds_of(str(extensions.get("retryAfterSeconds") or "")))
        if status in (401, 403) or code in ("UNAUTHORIZED", "FORBIDDEN"):
            raise AccessLost(said, whose="key")
        if code == "NOT_FOUND":
            raise _Gone(said)
        if status >= 500 or code == "UNEXPECTED":
            if may_leave:
                raise DeliveryUncertain(said)
            raise DeliveryUnavailable(said)
        raise DeliveryRefused(said, **({"reason": code} if code else {}))

    def _full(self, said: str, wait: float | None) -> NoReturn:
        raise QuotaReached(said, **({"retry_after_s": wait} if wait else {}))

    def _typed(self, made: Mapping[str, Any]) -> NoReturn:
        """A post Buffer did not make, by the type of its refusal."""
        kind, said = str(made.get("__typename")), str(made.get("message") or "")[:SAID]
        error: DeliveryError
        match kind:
            case "LimitReachedError":
                error = QuotaReached(said)
            case "UnauthorizedError":
                error = AccessLost(said, whose="account")
            case "UnexpectedError" | "RestProxyError":
                # One of its own services did not answer it: the post may be on its way.
                error = DeliveryUncertain(said or kind)
            case "InvalidInputError" if "still processing" in said:
                error = DeliveryUnavailable(said)
            case "None":
                error = DeliveryUncertain("Buffer's answer says nothing of the post")
            case _:
                error = DeliveryRefused(said or kind, reason=kind)
        raise error


def _system(error: Mapping[str, Any]) -> dict[str, Any]:
    extensions = error.get("extensions")
    code = extensions.get("code") if isinstance(extensions, dict) else None
    return {"message": str(error.get("message") or "")[:SAID], "code": code}


class _Gone(DeliveryRefused):
    """Buffer knows nothing by that name."""
