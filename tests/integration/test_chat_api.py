"""L1-12: Claude's panel through the API, with FakeLLM (never a paid call).

Acceptance: two selected images compared, each cited; « propose 3 variantes » gives a card
with its prompts and cost; « Lancer » starts 3 generations; nothing is launched without the
person's click, whatever the mode. The conversation is kept per exploration.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from studio_core.assets import AssetService, ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.media.synth import solid_png
from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import LLMCall
from tests.conftest import TEST_USER
from tests.integration.conftest import Lab

pytestmark = pytest.mark.integration
PURPOSE = "chat.lab"


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def universe(api: httpx.AsyncClient) -> str:
    r = await api.post("/universes", json={"slug": f"moon-{uuid.uuid4().hex[:6]}", "name": "Moon"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def exploration(api: httpx.AsyncClient, uid: str, title: str = "Essais") -> str:
    r = await api.post(
        f"/universes/{uid}/explorations", json={"kind": "free", "title": title}, headers=key()
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def draft(api: httpx.AsyncClient, uid: str, name: str = "Arthur") -> dict[str, Any]:
    r = await api.post(f"/universes/{uid}/drafts", json={"kind": "character", "name": name})
    assert r.status_code == 201, r.text
    entity: dict[str, Any] = r.json()["entity"]
    return entity


async def outputs(
    db: Database, store: ObjectStore, uid: str, eid: str, colours: list[tuple[int, int, int]]
) -> tuple[list[str], list[models.Asset]]:
    """A completed image generation of the exploration, one output per colour."""
    async with db.session() as s:
        assets = [
            (
                await AssetService(s, store, None, presign_ttl_s=60).put(  # type: ignore[arg-type]
                    solid_png(8, 8, rgb), mime="image/png", analyze=False
                )
            ).asset
            for rgb in colours
        ]
        generation = models.Generation(
            universe_id=uuid.UUID(uid),
            exploration_id=uuid.UUID(eid),
            media="image",
            operator="generate",
            backend_id="fake.image",
            model="fake",
            spec={
                "media": "image",
                "operator": "generate",
                "backend_id": "fake.image",
                "prompt": "a night watchman in the rain",
            },
            created_by=TEST_USER,
            status="completed",
        )
        s.add(generation)
        await s.flush()
        rows = [
            models.GenerationOutput(generation_id=generation.id, index=n, asset_id=a.id)
            for n, a in enumerate(assets)
        ]
        s.add_all(rows)
        await s.flush()
        return [str(o.id) for o in rows], assets


def text(value: str) -> dict[str, Any]:
    return {"segments": [{"kind": "text", "text": value}], "language": "fr"}


def mention(entity: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "mention",
        "entity": {"entity_id": entity["id"], "slug": entity["slug"]},
        "label": entity["name"],
    }


def events(body: str) -> list[tuple[str, Any]]:
    """The Server-Sent Events of a response, in order."""
    found = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        found.append((lines["event"], json.loads(lines["data"])))
    return found


async def send(lab: Lab, body: dict[str, Any]) -> list[tuple[str, Any]]:
    r = await lab.api.post("/chat", json={"workspace": "lab", **body})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    return events(r.text)


async def count(db: Database, model: type[Any]) -> int:
    async with db.session() as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


def variants(call: LLMCall) -> dict[str, Any]:
    match = re.search(r"^- \[\[([^\]]+)\]\]:", call.prompt, re.MULTILINE)
    assert match is not None, call.prompt
    slug = match.group(1)
    return {
        "text": "Trois pistes pour Arthur.",
        "comparison": None,
        "generation": {
            "media": "image",
            "rationale": "Trois ambiances de nuit",
            "variants": [
                {"label": label, "prompt": f"[[{slug}]] {scene}, cinematic light"}
                for label, scene in [
                    ("Pluie", "under heavy rain at night"),
                    ("Néon", "lit by a pink neon sign"),
                    ("Aube", "at dawn in the empty laundromat"),
                ]
            ],
        },
    }


# ------------------------------------------------------------------ comparison
async def test_two_selected_images_are_compared_each_cited(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    llm = FakeLLM().on(
        purpose=PURPOSE,
        contains="compare",
        respond={
            "text": "L'image 2 tient mieux la silhouette.",
            "comparison": {
                "criteria": ["silhouette", "lumière"],
                "items": [
                    {"image": 2, "strengths": "silhouette nette", "weaknesses": "fond vide"},
                    {"image": 1, "strengths": "lumière chaude", "weaknesses": "visage flou"},
                ],
                "verdict": "La 2 pour la planche.",
                "preferred_image": 2,
            },
            "generation": None,
        },
    )
    lab.app.state.assist_llm = llm
    uid = await universe(lab.api)
    eid = await exploration(lab.api, uid)
    ids, assets = await outputs(db, object_store, uid, eid, [(200, 30, 30), (30, 30, 200)])
    selection = [{"kind": "output", "id": i} for i in ids]

    estimate = await lab.api.post(
        "/chat/estimate",
        json={
            "universe_id": uid,
            "workspace": "lab",
            "exploration_id": eid,
            "selection": selection,
        },
    )
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["action"] == "chat"
    assert estimate.json()["model"] == "claude-opus-5-5"
    assert estimate.json()["estimated_usd"] > 0

    got = await send(
        lab,
        {
            "universe_id": uid,
            "exploration_id": eid,
            "message": text("Compare ces deux images"),
            "selection": selection,
        },
    )
    assert [e for e, _ in got] == ["message", "status", "message", "done"]
    user, answer = got[0][1], got[2][1]
    assert user["role"] == "user" and user["text"] == "Compare ces deux images"
    assert user["selection"] == selection
    assert (
        answer["role"] == "assistant" and answer["text"] == "L'image 2 tient mieux la silhouette."
    )

    [card] = answer["cards"]
    assert card["kind"] == "comparison"
    assert [(i["item_id"], i["asset_id"]) for i in card["items"]] == [
        (ids[1], str(assets[1].id)),
        (ids[0], str(assets[0].id)),
    ]
    assert [i["label"] for i in card["items"]] == ["Image 2", "Image 1"]
    assert card["items"][0]["asset"]["sha256"] == assets[1].sha256
    assert card["preferred_asset_id"] == str(assets[1].id)

    [call] = llm.calls
    assert [i.sha256 for i in call.images] == [a.sha256 for a in assets]
    assert "image 1, [[ref:1]]: output 1 of a image generation (fake)" in call.prompt
    assert 'made from the prompt "a night watchman in the rain"' in call.prompt
    assert "<message>\nCompare ces deux images\n</message>" in call.prompt
    assert "Mode: copilot." in call.system

    async with db.session() as s:
        entries = list(await s.scalars(select(models.CostLedgerEntry)))
    assert sorted((e.kind, e.scope, e.provider) for e in entries) == [
        ("reservation", "lab", "claude-opus-5-5"),
        ("settlement", "lab", "claude-opus-5-5"),
    ]

    history = await lab.api.get(
        "/chat/messages", params={"universe_id": uid, "workspace": "lab", "exploration_id": eid}
    )
    assert history.status_code == 200, history.text
    assert [(m["role"], m["id"]) for m in history.json()] == [
        ("user", user["id"]),
        ("assistant", answer["id"]),
    ]
    assert history.json()[1]["cards"] == answer["cards"]


# ------------------------------------------------------------------ generation card
@pytest.mark.parametrize("mode", ["director", "copilot", "autopilot"])
async def test_three_variants_are_a_priced_card_that_only_a_click_launches(
    lab: Lab, db: Database, mode: str
) -> None:
    llm = FakeLLM().on(purpose=PURPOSE, contains="variantes", respond=variants)
    lab.app.state.assist_llm = llm
    uid = await universe(lab.api)
    eid = await exploration(lab.api, uid)
    arthur = await draft(lab.api, uid)
    message = {
        "segments": [{"kind": "text", "text": "Propose 3 variantes de "}, mention(arthur)],
        "language": "fr",
    }
    got = await send(
        lab, {"universe_id": uid, "exploration_id": eid, "mode": mode, "message": message}
    )
    answer = got[2][1]
    [card] = answer["cards"]
    assert card["kind"] == "generation"
    assert card["backend_id"] == "fake.image"
    assert card["exploration_id"] == eid
    assert [v["label"] for v in card["variants"]] == ["Pluie", "Néon", "Aube"]
    for variant in card["variants"]:
        assert variant["spec"]["backend_id"] == "fake.image"
        assert variant["spec"]["n_outputs"] == 1
        assert variant["spec"]["prompt"].startswith("Arthur ")
        assert variant["prompt_doc"]["segments"][0]["entity"]["entity_id"] == arthur["id"]
        assert variant["estimated_usd"] == pytest.approx(0.4)
        assert variant["generation_id"] is None
    assert card["total_usd"] == pytest.approx(1.2)
    assert card["estimate"] == {
        "estimated_usd": pytest.approx(1.2),
        "blocking": None,
        "requires_confirmation": True,  # above 1 $: the person confirms the amount
    }
    assert f"Mode: {mode}." in llm.calls[0].system

    # Claude proposed; nothing left without the person's click, in any mode.
    assert await count(db, models.Generation) == 0
    assert lab.launcher.started == []

    path = f"/chat/messages/{answer['id']}/cards/0/launch"
    no_key = await lab.api.post(path, json={})
    assert no_key.status_code == 422
    unconfirmed = await lab.api.post(path, json={}, headers=key())
    assert unconfirmed.status_code == 409
    assert unconfirmed.json()["code"] == "confirmation_required"

    headers = key()
    launched = await lab.api.post(path, json={"confirm_usd": 1.2}, headers=headers)
    assert launched.status_code == 202, launched.text
    out = launched.json()
    generations = [g["id"] for g in out["generations"]]
    assert len(generations) == 3
    assert [uuid.UUID(g) for g in generations] == lab.launcher.started
    stored = out["message"]["cards"][0]
    assert [v["generation_id"] for v in stored["variants"]] == generations
    assert stored["launched_by"] == TEST_USER and stored["estimate"] is None
    async with db.session() as s:
        rows = list(await s.scalars(select(models.Generation)))
    assert {str(g.id) for g in rows} == set(generations)
    assert {str(g.exploration_id) for g in rows} == {eid}
    assert all(g.prompt_doc is not None for g in rows)

    replay = await lab.api.post(path, json={"confirm_usd": 1.2}, headers=headers)
    assert replay.status_code == 202 and replay.json() == out
    again = await lab.api.post(path, json={"confirm_usd": 1.2}, headers=key())
    assert again.status_code == 409
    assert again.json()["code"] == "invalid_state_transition"
    assert len(lab.launcher.started) == 3


async def test_a_card_outside_an_exploration_cannot_be_launched(lab: Lab) -> None:
    lab.app.state.assist_llm = FakeLLM().on(purpose=PURPOSE, respond=variants)
    uid = await universe(lab.api)
    arthur = await draft(lab.api, uid)
    message = {"segments": [{"kind": "text", "text": "variantes "}, mention(arthur)]}
    got = await send(lab, {"universe_id": uid, "message": message})
    answer = got[2][1]
    assert answer["exploration_id"] is None
    r = await lab.api.post(
        f"/chat/messages/{answer['id']}/cards/0/launch", json={"confirm_usd": 2}, headers=key()
    )
    assert r.status_code == 422
    assert r.json()["field"] == "exploration_id"


# ------------------------------------------------------------------ attempts and failures
async def test_an_answer_breaking_the_rules_is_sent_back_then_a_readable_error(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    def answer(call: LLMCall) -> dict[str, Any]:
        bad = "<errors>" not in call.prompt
        return {
            "text": "Voilà.",
            "comparison": None,
            "generation": {
                "media": "image",
                "rationale": "",
                "variants": [{"label": "Une", "prompt": "[[nobody]] walks" if bad else "a cat"}],
            },
        }

    llm = FakeLLM().on(purpose=PURPOSE, respond=answer)
    lab.app.state.assist_llm = llm
    uid = await universe(lab.api)
    got = await send(lab, {"universe_id": uid, "message": text("une image")})
    assert got[2][0] == "message"
    assert len(llm.calls) == 2
    assert "[[nobody]] is not a mention of the prompt" in llm.calls[1].prompt
    assert got[2][1]["cards"][0]["variants"][0]["spec"]["prompt"] == "a cat"

    always_bad = FakeLLM(
        default={"text": " ", "comparison": None, "generation": None},
    )
    lab.app.state.assist_llm = always_bad
    failed = await send(lab, {"universe_id": uid, "message": text("encore")})
    assert [e for e, _ in failed] == ["message", "status", "error", "done"]
    problem = failed[2][1]
    assert problem["code"] == "agent_output_invalid"
    assert problem["errors"] == ["text: must not be empty"]
    assert len(always_bad.calls) == 3
    roles = [
        m["role"]
        for m in (
            await lab.api.get("/chat/messages", params={"universe_id": uid, "workspace": "lab"})
        ).json()
    ]
    assert roles == ["user", "assistant", "user"]  # the failed turn keeps the message only


async def test_the_conversation_is_kept_per_exploration_and_read_back(lab: Lab) -> None:
    llm = FakeLLM(default={"text": "D'accord.", "comparison": None, "generation": None})
    lab.app.state.assist_llm = llm
    uid = await universe(lab.api)
    first, second = await exploration(lab.api, uid, "A"), await exploration(lab.api, uid, "B")
    await send(lab, {"universe_id": uid, "exploration_id": first, "message": text("bonjour A")})
    await send(lab, {"universe_id": uid, "exploration_id": second, "message": text("salut B")})
    await send(lab, {"universe_id": uid, "exploration_id": first, "message": text("et ensuite")})

    third = llm.calls[2].prompt
    assert "<user>bonjour A</user>\n<assistant>D'accord.</assistant>" in third
    assert "salut B" not in third
    assert 'They are in the exploration "A"' in third

    def texts(eid: str | None) -> Any:
        params = {"universe_id": uid, "workspace": "lab"}
        if eid:
            params["exploration_id"] = eid
        return lab.api.get("/chat/messages", params=params)

    assert [m["text"] for m in (await texts(first)).json()] == [
        "bonjour A",
        "D'accord.",
        "et ensuite",
        "D'accord.",
    ]
    assert [m["text"] for m in (await texts(second)).json()] == ["salut B", "D'accord."]
    assert (await texts(None)).json() == []


async def test_refusals_before_claude_is_called(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    llm = FakeLLM(default={"text": "ok", "comparison": None, "generation": None})
    lab.app.state.assist_llm = llm
    uid, other = await universe(lab.api), await universe(lab.api)
    foreign, _ = await outputs(
        db, object_store, other, await exploration(lab.api, other), [(1, 2, 3)]
    )

    production = await lab.api.post(
        "/chat", json={"universe_id": uid, "workspace": "production", "message": text("hey")}
    )
    assert production.status_code == 422 and production.json()["field"] == "workspace"
    empty = await lab.api.post(
        "/chat", json={"universe_id": uid, "workspace": "lab", "message": {"segments": []}}
    )
    assert empty.status_code == 422 and empty.json()["field"] == "message"
    stranger = await lab.api.post(
        "/chat",
        json={
            "universe_id": uid,
            "workspace": "lab",
            "message": text("regarde"),
            "selection": [{"kind": "output", "id": foreign[0]}],
        },
    )
    assert stranger.status_code == 404
    lab.app.state.assist_llm = None
    unconfigured = await lab.api.post(
        "/chat", json={"universe_id": uid, "workspace": "lab", "message": text("hey")}
    )
    assert unconfigured.status_code == 503
    assert llm.calls == []
    assert await count(db, models.ChatMessage) == 0
