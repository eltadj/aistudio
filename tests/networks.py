"""Zernio and Buffer as their documentation describes them, in memory (D-04, D-05): the pages the
adapters read are answered here, never by the network. `trouble` makes one request go wrong."""

from __future__ import annotations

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
