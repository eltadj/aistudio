"""L2-06: a person adopts style images as the universe's art direction; new images follow them.

Claude may propose looks and write the guide; only a person changes `universes.style`.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from services.api.main import create_app
from studio_core.assets import AssetService, ObjectStore
from studio_core.config import load_lab_presets
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.media.synth import solid_png
from studio_core.providers.fake import FakeLLM
from tests.conftest import make_settings, make_token
from tests.integration.test_references_api import world

pytestmark = pytest.mark.integration
AUTH = {"Authorization": f"Bearer {make_token()}"}
AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:art-director'})}"}
LAB = load_lab_presets(Path(__file__).resolve().parents[2] / "config").references
GUIDE = (
    "Trait encré irrégulier, formes rondes. Palette : bleu nuit, ocre, rose néon. Lumière basse "
    "et dure, grain de papier visible. Cadre large, beaucoup d’air. Éviter les dégradés lisses."
)
SCENE = "a night laundromat with a girl folding sheets, "
LOOKS = [
    ("line", SCENE + "thick uneven ink outlines, flat colour, sparse shadows"),
    ("colour", SCENE + "gouache masses without outline, night blue and neon pink only"),
    ("light", "one hard lamp cuts paper silhouettes of a girl and washing machines"),
    ("texture", "clay puppets and felt sheets photographed on a tiny handmade laundromat set"),
]


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


@pytest.fixture
async def make(
    db: Database, migrated_url: str, object_store: ObjectStore
) -> AsyncIterator[Callable[..., tuple[httpx.AsyncClient, FakeLLM]]]:
    clients: list[httpx.AsyncClient] = []

    def build(*responders: Any) -> tuple[httpx.AsyncClient, FakeLLM]:
        llm = FakeLLM(*responders)
        app = create_app(
            settings=make_settings(migrated_url), db=db, store=object_store, assist_llm=llm
        )
        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
        )
        clients.append(api)
        return api, llm

    yield build
    for client in clients:
        await client.aclose()


async def picture(db: Database, store: ObjectStore, rgb: tuple[int, int, int]) -> models.Asset:
    async with db.session() as s:
        stored = await AssetService(s, store, None, presign_ttl_s=60).put(  # type: ignore[arg-type]
            solid_png(64, 36, rgb), mime="image/png", analyze=False
        )
        stored.asset.width, stored.asset.height = 64, 36  # not measured without analysis
        return stored.asset


async def plan(api: httpx.AsyncClient, uid: str, **fields: Any) -> dict[str, Any]:
    body = {
        "universe_id": uid,
        "backend_id": "fake.image",
        "operator": "generate",
        "prompt_doc": {
            "ir_version": "1",
            "segments": [{"kind": "text", "text": "a quiet street under the rain"}],
        },
        **fields,
    }
    r = await api.post("/references/plan", json=body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_an_adopted_style_image_follows_every_new_image(
    make: Callable[..., Any], db: Database, object_store: ObjectStore
) -> None:
    api, _ = make()
    r = await api.post(
        "/universes",
        json={
            "slug": f"moon-{uuid.uuid4().hex[:6]}",
            "name": "Moon",
            "style": {"format": "9:16", "episode_s": 45},
        },
    )
    uid = r.json()["id"]
    assert (await plan(api, uid))["references"] == []

    first, second = (
        await picture(db, object_store, (20, 40, 90)),
        await picture(db, object_store, (90, 40, 20)),
    )
    body = {"anchors": [str(first.id), str(second.id)], "guide": f"  {GUIDE}  "}
    # An agent describes a style; it never sets it, by this route or by the general one.
    for call in (
        api.put(f"/universes/{uid}/style", json=body, headers={**key(), **AGENT}),
        api.patch(f"/universes/{uid}", json={"style": {}}, headers={**key(), **AGENT}),
    ):
        assert (await call).status_code == 403
    r = await api.put(f"/universes/{uid}/style", json=body, headers=key())
    assert r.status_code == 200, r.text
    style = r.json()["style"]
    assert (style["format"], style["episode_s"], style["guide"]) == ("9:16", 45, GUIDE)
    assert [a["asset_id"] for a in style["anchors"]] == [str(first.id), str(second.id)]
    assert style["anchors"][0]["sha256"] == first.sha256
    assert (style["anchors"][0]["width"], style["anchors"][0]["height"]) == (64, 36)

    # A new image follows the first one, says so, and the person may leave it out.
    planned = await plan(api, uid)
    [ref] = [r["reference"] for r in planned["references"]]
    assert ref["item"]["asset_id"] == str(first.id)
    assert (ref["item"]["role"], ref["source"], ref["scope"]) == ("style", "auto", "approved")
    assert "Follow only the art style of @Image1" in planned["prompt"]
    remove = {"ir_version": "1", "op": "remove", "target_asset_id": str(first.id)}
    without = await plan(api, uid, overrides=[remove])
    assert without["references"] == [] and "art style" not in without["prompt"]

    # So does a new video, made as one picture (ST-39), unless it starts from an image: the style
    # is there already.
    video = await plan(api, uid, backend_id="fake.video")
    assert [r["reference"]["item"]["asset_id"] for r in video["references"]] == [str(first.id)]
    assert video["prompt"].endswith(f"{LAB.one_drawing} {LAB.sharp_set}")
    start = {"segments": [{"kind": "ref", "asset_id": str(second.id)}]}
    begun = await plan(api, uid, backend_id="fake.video", prompt_doc=start)
    assert [r["reference"]["item"]["asset_id"] for r in begun["references"]] == [str(second.id)]
    assert begun["prompt"].endswith(f"{LAB.as_opened} {LAB.sharp_set}")

    # An exploration of another style starts from nothing, a video there too.
    r = await api.post(
        f"/universes/{uid}/explorations",
        json={"kind": "style", "title": "Un autre trait"},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    apart = {"exploration_id": r.json()["id"]}
    assert (await plan(api, uid, **apart))["references"] == []
    assert (await plan(api, uid, **apart, backend_id="fake.video"))["references"] == []

    # Only the guide: the images stay. No image any more: nothing follows.
    r = await api.put(f"/universes/{uid}/style", json={"guide": "Autre."}, headers=key())
    assert len(r.json()["style"]["anchors"]) == 2 and r.json()["style"]["guide"] == "Autre."
    r = await api.put(f"/universes/{uid}/style", json={"anchors": []}, headers=key())
    assert "anchors" not in r.json()["style"] and r.json()["style"]["guide"] == "Autre."
    assert (await plan(api, uid))["references"] == []
    r = await api.put(
        f"/universes/{uid}/style", json={"anchors": [str(uuid.uuid4())]}, headers=key()
    )
    assert r.status_code == 404


async def test_two_characters_and_the_style_share_one_request(
    make: Callable[..., Any], db: Database, object_store: ObjectStore
) -> None:
    api, _ = make()
    w = await world(db, api)
    image = await picture(db, object_store, (10, 60, 60))
    r = await api.put(
        f"/universes/{w.universe_id}/style", json={"anchors": [str(image.id)]}, headers=key()
    )
    assert r.status_code == 200, r.text
    doc = {
        "ir_version": "1",
        "segments": [
            {
                "kind": "mention",
                "entity": {"entity_id": e["id"], "slug": e["slug"]},
                "label": e["name"],
            }
            if e
            else {"kind": "text", "text": " argues with "}
            for e in (w.mira, None, w.zoe)
        ],
    }
    planned = await plan(api, w.universe_id, prompt_doc=doc)
    people = [r["entity_name"] for r in planned["references"]]
    assert people.count("Mira") >= 1 and people.count("Zoé") >= 1
    assert [r["reference"]["item"]["role"] for r in planned["references"]].count("style") == 1
    assert "Mira and Zoé are different people" in planned["prompt"]


async def test_claude_proposes_looks_then_writes_the_guide_of_the_images(
    make: Callable[..., Any], db: Database, object_store: ObjectStore
) -> None:
    looks = {
        "directions": [
            {"axis": axis, "title": axis, "pitch": "Un autre dessin.", "prompt": text}
            for axis, text in LOOKS
        ]
    }
    answers = iter([looks, {"guide": "Trop court."}, {"guide": GUIDE}])
    api, llm = make(lambda call: next(answers))
    r = await api.post("/universes", json={"slug": f"m-{uuid.uuid4().hex[:6]}", "name": "Moon"})
    uid = r.json()["id"]
    body: dict[str, Any] = {"universe_id": uid, "idea": "papier découpé", "count": 4}
    r = await api.post("/assist/estimate", json={"action": "style_directions", **body})
    assert r.status_code == 200 and r.json()["estimated_usd"] > 0 and llm.calls == []
    r = await api.post("/assist/style-directions", json=body, headers=key())
    assert r.status_code == 200, r.text
    assert [(d["axis"], d["prompt"]) for d in r.json()["directions"]] == LOOKS
    assert "papier découpé" in llm.calls[0].prompt

    image = await picture(db, object_store, (200, 90, 40))
    body = {"universe_id": uid, "asset_ids": [str(image.id)]}
    r = await api.post("/assist/style-guide", json=body, headers=key())
    assert r.status_code == 200, r.text
    assert (r.json()["guide"], r.json()["attempts"]) == (GUIDE, 2)
    assert len(llm.calls[1].images) == 1
    # Proposed only: the universe keeps its style until a person adopts it.
    async with db.session() as s:
        style = await s.scalar(select(models.Universe.style).where(models.Universe.id == uid))
    assert style == {}
