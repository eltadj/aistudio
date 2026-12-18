"""M0-05: RFC 9457 errors, JWT auth, OpenAPI export."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi import APIRouter
from pydantic import BaseModel

from services.api.deps import UserDep
from services.api.main import create_app
from studio_core.errors import BudgetExceeded
from tests.conftest import make_settings, make_token

ROOT = Path(__file__).resolve().parents[2]


class Body(BaseModel):
    n: int


def _app():  # type: ignore[no-untyped-def]
    app = create_app(settings=make_settings())
    router = APIRouter(prefix="/api/v1/_test")

    @router.get("/budget")
    async def budget() -> None:
        raise BudgetExceeded("episode would exceed $50", episode_id="e1")

    @router.post("/body")
    async def body(payload: Body) -> Body:
        return payload

    @router.get("/me")
    async def me(user: UserDep) -> dict[str, str]:
        return {"user": user}

    @router.get("/crash")
    async def crash() -> None:
        raise RuntimeError("boom")

    app.include_router(router)
    return app


@pytest.fixture
async def client():  # type: ignore[no-untyped-def]
    transport = httpx.ASGITransport(app=_app(), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_domain_error_is_problem_json(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/_test/budget")
    assert r.status_code == 409
    assert r.headers["content-type"] == "application/problem+json"
    assert r.json() == {
        "type": "/problems/budget_exceeded",
        "title": "Budget exceeded",
        "status": 409,
        "detail": "episode would exceed $50",
        "code": "budget_exceeded",
        "instance": "/api/v1/_test/budget",
        "episode_id": "e1",
    }


async def test_validation_and_not_found(client: httpx.AsyncClient) -> None:
    r = await client.post("/api/v1/_test/body", json={"n": "x"})
    assert r.status_code == 422
    assert r.json()["code"] == "invalid_input"
    assert r.json()["errors"][0]["loc"] == ["body", "n"]
    r = await client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.headers["content-type"] == "application/problem+json"
    assert r.json()["code"] == "not_found"


async def test_unhandled_error_hides_details(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/_test/crash")
    assert r.status_code == 500
    assert r.json()["code"] == "internal_error"
    assert "boom" not in r.text


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        (lambda: make_token(), 200),
        (lambda: None, 401),
        (lambda: make_token("intruder@example.com"), 401),
        (lambda: make_token(ttl_s=-10), 401),
        (lambda: make_token(audience="other"), 401),
        (lambda: "not-a-jwt", 401),
    ],
)
async def test_jwt_auth(client: httpx.AsyncClient, token, expected: int) -> None:  # type: ignore[no-untyped-def]
    value = token()
    headers = {"Authorization": f"Bearer {value}"} if value else {}
    r = await client.get("/api/v1/_test/me", headers=headers)
    assert r.status_code == expected, r.text
    if expected == 200:
        assert r.json() == {"user": "creator@example.com"}
    else:
        assert r.json()["code"] == "unauthorized"
        assert r.headers["www-authenticate"] == "Bearer"


def test_committed_openapi_is_up_to_date() -> None:
    committed = json.loads((ROOT / "packages/ts-types/openapi.json").read_text())
    current = json.loads(json.dumps(create_app().openapi(), sort_keys=True))
    assert committed == current, "run `pnpm gen:api` and commit the result"
    assert "/api/v1/health" in current["paths"]
