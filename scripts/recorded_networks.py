"""Zernio and Buffer as their documentation describes them, in memory (D-04, D-05): the pages the
adapters read are answered here, never by the network. `troubles` makes a request go wrong. Read by
the tests of the adapters and by the production rehearsal (`scripts/e2e_prod.py`, D-08)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any

import httpx

from studio_core.distribution.fake import Trouble

ZERNIO = "https://api.zernio.com/v2"
STORAGE = "https://storage.example.com"
CATEGORY = {"refused": "user_content", "access": "auth_expired"}


def error(status: int, code: str, message: str, **more: Any) -> httpx.Response:
    headers = {"Retry-After": str(more.pop("retry_after"))} if "retry_after" in more else {}
    body = {
        "error": {
            "code": code,
            "type": "error",
            "message": message,
            "param": None,
            "issues": [],
            "requestId": "req_1",
            "retryable": status >= 500,
            "docUrl": "https://docs.zernio.com",
            **more,
        }
    }
    return httpx.Response(status, json=body, headers=headers)


class ZernioWorld:
    """What Zernio holds, and the pages it answers."""

    key = "zk-test"

    def __init__(self) -> None:
        self.posts: list[dict[str, Any]] = []
        self.bodies: list[dict[str, Any]] = []  # the requests that made a post
        self.uploads: dict[str, dict[str, Any]] = {}  # by idempotency key
        self.stored: dict[str, bytes] = {}
        self.troubles: dict[str, list[Trouble]] = {}
        self.later: dict[str, dict[str, Any]] = {}  # what a post will become, by id
        self.seen: list[httpx.Request] = []
        self.accounts = [
            self._account("yt-1", "youtube", "Studio Démo", youtubeLongUploadsStatus="allowed"),
            self._account("fb-1", "facebook", "Studio Démo (Page)"),
        ]

    @staticmethod
    def _account(ref: str, platform: str, name: str, **more: Any) -> dict[str, Any]:
        return {
            "id": ref,
            "platform": platform,
            "username": name.lower(),
            "displayName": name,
            "profileUrl": f"https://{platform}.com/studiodemo",
            "status": "connected",
            "platformStatus": "active",
            "isActive": True,
            "isEnabled": True,
            "needsReconnection": False,
            "youtubeLongUploadsStatus": None,
            **more,
        }

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.answer)

    def of(self, platform: str) -> list[dict[str, Any]]:
        return [p for p in self.posts if p["platforms"][0]["platform"] == platform]

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        url = str(request.url)
        if url.startswith(STORAGE):
            assert "Authorization" not in request.headers, "the key goes to Zernio alone"
            name = request.url.path.strip("/")
            assert request.headers["Content-Length"] == str(len(request.content))
            self.stored[name] = request.content
            return httpx.Response(200)
        assert url.startswith(ZERNIO)
        if request.headers.get("Authorization") != f"Bearer {self.key}":
            return error(401, "invalid_credentials", "Invalid API key")
        path = request.url.path.removeprefix("/v2")
        match (request.method, path.strip("/").split("/")):
            case ("GET", ["accounts"]):
                wanted = request.url.params["platforms"].split(",")
                rows = [a for a in self.accounts if a["platform"] in wanted]
                return self._page(rows, request)
            case ("POST", ["media", "uploads"]):
                return self._upload(request)
            case ("POST", ["media", "uploads", ref, "complete"]):
                if ref not in self.stored:
                    return error(404, "not_found", "The file is not there yet")
                url = f"https://media.zernio.com/{ref}"
                return httpx.Response(200, json={"id": ref, "url": url, "status": "completed"})
            case ("POST", ["posts"]):
                return self._post(request)
            case ("GET", ["posts"]):
                wanted_key = request.url.params["externalId"]
                rows = [p for p in self.posts if p["externalId"] == wanted_key]
                return self._page(rows, request)
            case (method, ["posts", ref]):
                found = next((p for p in self.posts if p["id"] == ref), None)
                if found is None:
                    return error(404, "not_found", "Post not found")
                if method == "DELETE":
                    self.posts.remove(found)
                    return httpx.Response(200, json={"id": ref, "deleted": True})
                shown = json.loads(json.dumps(found))
                self._moves(found)
                return httpx.Response(200, json=shown)
        return error(404, "not_found", f"no page {request.method} {path}")

    def _page(self, rows: list[dict[str, Any]], request: httpx.Request) -> httpx.Response:
        """One row a page, so that the pages after the first are read too."""
        start = int(request.url.params.get("cursor", 0))
        more = start + 1 < len(rows)
        page = {"hasMore": more, "nextCursor": str(start + 1) if more else None}
        return httpx.Response(200, json={"data": rows[start : start + 1], "pagination": page})

    def _upload(self, request: httpx.Request) -> httpx.Response:
        key = request.headers["Idempotency-Key"]
        if key not in self.uploads:
            ref = f"up-{len(self.uploads) + 1}"
            self.uploads[key] = {
                "id": ref,
                "uploadUrl": f"{STORAGE}/{ref}?X-Amz-Signature=abc",
                "url": f"https://media.zernio.com/{ref}",
                "expiresIn": 3600,
            }
        return httpx.Response(201, json=self.uploads[key])

    def _post(self, request: httpx.Request) -> httpx.Response:
        body, key = json.loads(request.content), request.headers["Idempotency-Key"]
        leg = body["platforms"][0]
        known = next((p for p in self.posts if p["externalId"] == key), None)
        if known is not None:
            same = self.bodies[self.posts.index(known)] == body
            if not same:
                return error(422, "idempotency_key_reused", "Used with a different body")
            return httpx.Response(202, json=known, headers={"Idempotent-Replayed": "true"})
        waiting = self.troubles.get(leg["platform"]) or []
        trouble = waiting.pop(0) if waiting else None
        match trouble:
            case "access":
                return error(409, "account_disconnected", "Reconnect the account")
            case "quota":
                return error(429, "rate_limited", "Too many posts today", retry_after=3600)
            case "refused":
                return error(422, "platform_validation_failed", "The video is too long")
            case "down":
                return error(503, "temporarily_unavailable", "Try again")
            case "lost":
                raise httpx.ReadTimeout("no answer", request=request)
        ref = f"post-{len(self.posts) + 1}"
        post = {
            "id": ref,
            "status": "scheduled",
            "externalId": key,
            "content": body.get("content"),
            "createdAt": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "platforms": [
                {
                    "id": f"leg-{ref}",
                    "platform": leg["platform"],
                    "accountId": leg["accountId"],
                    "status": "pending",
                    "publishedAt": None,
                    "platformPostUrl": None,
                    "error": None,
                }
            ],
        }
        self.posts.append(post)
        self.bodies.append(body)
        self.later[ref] = {"trouble": trouble}
        if trouble == "lost_answer":
            raise httpx.ReadTimeout("no answer", request=request)
        return httpx.Response(202, json=json.loads(json.dumps(post)))

    def _moves(self, post: dict[str, Any]) -> None:
        """Asked again, a post is a little further: waiting, being uploaded, then over."""
        leg = post["platforms"][0]
        if leg["status"] == "pending":
            leg["status"], post["status"] = "uploading", "publishing"
        elif leg["status"] == "uploading":
            if self.later[post["id"]]["trouble"] == "refused_later":
                post["status"] = leg["status"] = "failed"
                leg["error"] = {
                    "message": "The network refused the video",
                    "category": "platform_rejected",
                    "source": "platform",
                }
                return
            post["status"] = leg["status"] = "published"
            leg["publishedAt"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            leg["platformPostUrl"] = f"https://{leg['platform']}.com/watch/{post['id']}"


BUFFER = "https://api.buffer.com"
UPLOADS = "https://uploads.buffer.com/uploads"
WINDOWS = {
    "RateLimit": '"15m"; r=98; t=897, "24h"; r=598; t=86397, "30d"; r={left}; t=696980',
    "RateLimit-Policy": (
        '"15m"; q=150; w=900; pk=:Zg:, "24h"; q=600; w=86400; pk=:Zg:, '
        '"30d"; q=3000; w=2592000; pk=:Zg:'
    ),
}
SERVICE_OF = {"tiktok": "tiktok", "instagram": "instagram", "x": "twitter"}


class BufferWorld:
    """What Buffer holds, and the answers of its GraphQL API and of its uploads."""

    key = "bk-test"
    organization = "org-1"

    def __init__(self) -> None:
        self.posts: list[dict[str, Any]] = []
        self.inputs: list[dict[str, Any]] = []  # the `createPost` that made one
        self.assets: dict[str, bytes] = {}
        self.unfinished: dict[str, tuple[int, bytes]] = {}  # uploads in parts: length, so far
        self.troubles: dict[str, list[Trouble]] = {}
        self.later: dict[str, Trouble | None] = {}
        self.asked: list[tuple[str, dict[str, Any]]] = []  # operation and variables
        self.left = 3000
        self.channels = [
            self._channel("ch-tt", "tiktok", "studio.demo", "business"),
            self._channel("ch-ig", "instagram", "studio.demo", "business"),
            self._channel("ch-x", "twitter", "studiodemo", "profile"),
            self._channel("ch-li", "linkedin", "Studio", "page"),
        ]

    @staticmethod
    def _channel(ref: str, service: str, name: str, kind: str) -> dict[str, Any]:
        return {
            "id": ref,
            "service": service,
            "type": kind,
            "name": name,
            "displayName": name.title(),
            "externalLink": f"https://{service}.com/{name}",
            "isDisconnected": False,
            "isLocked": False,
        }

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.answer)

    def of(self, network: str) -> list[dict[str, Any]]:
        mine = {c["id"] for c in self.channels if c["service"] == SERVICE_OF[network]}
        return [p for p in self.posts if p["channelId"] in mine]

    def answer(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == f"Bearer {self.key}" or (
            request.url.host == "api.buffer.com"
        )
        if str(request.url).startswith(UPLOADS):
            return self._upload(request)
        assert str(request.url).rstrip("/") == BUFFER
        self.left -= 1
        headers = {k: v.format(left=self.left) for k, v in WINDOWS.items()}
        if request.headers.get("Authorization") != f"Bearer {self.key}":
            return self._error("UNAUTHORIZED", "Not authorized")
        body = json.loads(request.content)
        name = body["query"].split("(")[0].split("{")[0].split()[1]
        given = body["variables"]
        self.asked.append((name, given))
        match name:
            case "Organizations":
                rows = [{"id": self.organization, "name": "Studio"}]
                data: dict[str, Any] = {"account": {"organizations": rows}}
            case "Channels":
                assert given["input"] == {"organizationId": self.organization}
                data = {"channels": self.channels}
            case "CreatePost":
                return self._create(given["input"], request, headers)
            case "Posts":
                wanted = given["input"]["filter"]
                since = datetime.fromisoformat(wanted["createdAt"]["start"])
                rows = [
                    p
                    for p in reversed(self.posts)
                    if datetime.fromisoformat(p["createdAt"]) >= since
                    and p["channelId"] in wanted.get("channelIds", [p["channelId"]])
                ]
                shown = json.loads(json.dumps(rows))
                if "channelIds" not in wanted:
                    for post in rows:
                        self._moves(post)
                data = {"posts": {"edges": [{"node": p} for p in shown[: given["first"]]]}}
            case "Post":
                found = next((p for p in self.posts if p["id"] == given["input"]["id"]), None)
                if found is None:
                    return self._error("NOT_FOUND", "Post not found")
                data = {"post": found}
            case "DeletePost":
                self.posts = [p for p in self.posts if p["id"] != given["input"]["id"]]
                data = {"deletePost": {"__typename": "DeletePostSuccess", **given["input"]}}
            case _:
                raise AssertionError(f"no query {name}")
        return httpx.Response(200, json={"data": data}, headers=headers)

    @staticmethod
    def _error(code: str, message: str, **extensions: Any) -> httpx.Response:
        error = {"message": message, "extensions": {"code": code, **extensions}}
        return httpx.Response(200, json={"data": None, "errors": [error]})

    def _create(
        self, given: dict[str, Any], request: httpx.Request, headers: dict[str, str]
    ) -> httpx.Response:
        channel = next(c for c in self.channels if c["id"] == given["channelId"])
        assert given["assets"][0]["video"]["id"] in self.assets, "the file was uploaded first"
        waiting = self.troubles.get(channel["service"]) or []
        trouble = waiting.pop(0) if waiting else None

        def typed(kind: str, message: str) -> httpx.Response:
            made = {"createPost": {"__typename": kind, "message": message}}
            return httpx.Response(200, json={"data": made}, headers=headers)

        match trouble:
            case "access":
                return typed("UnauthorizedError", "Please reconnect this channel")
            case "quota":
                return httpx.Response(429, json={}, headers={"Retry-After": "753"})
            case "refused":
                return typed("InvalidInputError", "The video is too long")
            case "down":
                raise httpx.ConnectError("refused", request=request)
            case "lost":
                raise httpx.ReadTimeout("no answer", request=request)
        ref = f"bp-{len(self.posts) + 1}"
        post = {
            "id": ref,
            "channelId": given["channelId"],
            "text": given["text"],
            "status": "scheduled",
            "createdAt": datetime.now(UTC).isoformat(),
            "sentAt": None,
            "externalLink": None,
            "notificationStatus": None,
            "error": None,
        }
        self.posts.append(post)
        self.inputs.append(given)
        self.later[ref] = trouble
        if trouble == "lost_answer":
            raise httpx.ReadTimeout("no answer", request=request)
        made = {"createPost": {"__typename": "PostActionSuccess", "post": dict(post)}}
        return httpx.Response(200, json={"data": made}, headers=headers)

    def _moves(self, post: dict[str, Any]) -> None:
        if post["status"] == "scheduled":
            post["status"] = "sending"
        elif post["status"] == "sending":
            if self.later[post["id"]] == "refused_later":
                post["status"] = "error"
                post["error"] = {"message": "The video could not be processed", "rawError": None}
                return
            post["status"] = "sent"
            post["sentAt"] = datetime.now(UTC).isoformat()
            post["externalLink"] = f"https://network.example/{post['id']}"

    def _upload(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Tus-Resumable"] == "1.0.0"
        if request.method == "PATCH":
            ref = request.url.path.rsplit("/", 1)[-1]
            length, so_far = self.unfinished[ref]
            assert int(request.headers["Upload-Offset"]) == len(so_far)
            so_far += request.content
            self.unfinished[ref] = (length, so_far)
            return self._stored(ref, so_far, 200) if len(so_far) == length else httpx.Response(204)
        said = dict(pair.split(" ") for pair in request.headers["Upload-Metadata"].split(","))
        facts = {k: base64.b64decode(v).decode() for k, v in said.items()}
        assert facts["organizationId"] == self.organization and facts["filename"]
        length = int(request.headers["Upload-Length"])
        ref = f"as-{len(self.assets) + len(self.unfinished) + 1}"
        if not request.content:
            self.unfinished[ref] = (length, b"")
            return httpx.Response(201, headers={"Location": f"/uploads/{ref}"})
        assert length == len(request.content)
        return self._stored(ref, request.content, 201)

    def _stored(self, ref: str, data: bytes, status: int) -> httpx.Response:
        self.assets[ref] = data
        self.unfinished.pop(ref, None)
        body = {"id": ref, "type": "video", "size": len(data), "status": "ready"}
        return httpx.Response(status, json=body)
