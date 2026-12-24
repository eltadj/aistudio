"""L1-04: references proposed for a Lab prompt, and the prompt rendered with their tags."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from services.api.main import create_app
from studio_core.assets import Actor, CapsuleService, ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.integration
AUTH = {"Authorization": f"Bearer {make_token()}"}
HUMAN = Actor("human", "creator@example.com")


@dataclass
class Launcher:
    started: list[uuid.UUID] = field(default_factory=list)

    async def start(self, generation_id: uuid.UUID) -> None:
        self.started.append(generation_id)

    async def cancel(self, generation_id: uuid.UUID) -> bool:
        return True


@pytest.fixture
async def api(
    db: Database, migrated_url: str, object_store: ObjectStore
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        settings=make_settings(migrated_url), db=db, store=object_store, launcher=Launcher()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
    ) as client:
        yield client


async def asset(db: Database, name: str = "") -> models.Asset:
    """An image; with a `name`, always the same hash, so a fake clip always has the same colours."""
    unique = uuid.uuid4()
    sha = hashlib.sha256(name.encode() or unique.bytes).hexdigest()
    async with db.session() as s:
        row = models.Asset(
            sha256=sha,
            kind="image",
            mime="image/png",
            bytes=10,
            storage_key=f"cas/{unique.hex}.png",
            width=512,
            height=512,
        )
        s.add(row)
        await s.flush()
        await s.refresh(row)
        return row


async def reference(
    db: Database,
    entity: uuid.UUID,
    *,
    yaw: int | None,
    role: str = "view",
    outfit: str | None = None,
    anchor: bool = False,
    approve: bool = True,
    name: str = "",
) -> uuid.UUID:
    row = await asset(db, name)
    async with db.session() as s:
        svc = CapsuleService(s)
        item = await svc.add(
            entity, row.id, role=role, actor=HUMAN, view_yaw=yaw, outfit_slug=outfit
        )
        if approve:
            await svc.approve(item.id, actor=HUMAN, anchor=anchor)
    return row.id


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


@dataclass
class World:
    universe_id: str
    mira: dict[str, Any]
    zoe: dict[str, Any]
    assets: dict[str, uuid.UUID]


async def world(db: Database, api: httpx.AsyncClient) -> World:
    r = await api.post("/universes", json={"slug": f"moon-{uuid.uuid4().hex[:6]}", "name": "Moon"})
    assert r.status_code == 201, r.text
    uid = str(r.json()["id"])
    r = await api.post(
        f"/universes/{uid}/entities",
        json={"kind": "character", "slug": "mira", "name": "Mira"},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    mira = r.json()["entity"]
    r = await api.post(
        f"/universes/{uid}/drafts", json={"kind": "character", "name": "Zoé"}, headers=key()
    )
    assert r.status_code == 201, r.text
    zoe = r.json()["entity"]
    mira_id, zoe_id = uuid.UUID(mira["id"]), uuid.UUID(zoe["id"])
    assets = {
        "mira_front": await reference(db, mira_id, yaw=0, role="anchor", anchor=True),
        "mira_left": await reference(db, mira_id, yaw=-40),
        "mira_right": await reference(db, mira_id, yaw=45),
        "mira_candidate": await reference(db, mira_id, yaw=-45, approve=False),
        "zoe_front": await reference(db, zoe_id, yaw=0, role="anchor", anchor=True),
    }
    return World(uid, mira, zoe, assets)


def mention(entity: dict[str, Any], label: str) -> dict[str, Any]:
    return {
        "kind": "mention",
        "entity": {"entity_id": entity["id"], "slug": entity["slug"]},
        "label": label,
    }


def text(value: str) -> dict[str, Any]:
    return {"kind": "text", "text": value}


async def test_a_prompt_gets_its_references_with_reasons_and_tags(
    db: Database, api: httpx.AsyncClient
) -> None:
    w = await world(db, api)
    sketch = await asset(db)
    doc = {
        "segments": [
            mention(w.mira, "Mira"),
            text(" hands a cup to "),
            mention(w.zoe, "Zoé"),
            text(", like "),
            {"kind": "ref", "asset_id": str(sketch.id)},
        ]
    }
    r = await api.post(
        "/references/plan",
        json={
            "universe_id": w.universe_id,
            "prompt_doc": doc,
            "backend_id": "fake.image",
            "camera_preset": "three_quarter_left",
        },
    )
    assert r.status_code == 200, r.text
    plan = r.json()
    rows = [
        (
            x["tag"],
            x["reference"]["item"]["asset_id"],
            x["reference"]["source"],
            x["reference"]["scope"],
            x["reference"]["item"]["reason"],
            x["entity_name"],
        )
        for x in plan["references"]
    ]
    a = {k: str(v) for k, v in w.assets.items()}
    assert rows == [
        ("@Image1", a["mira_front"], "auto", "canonical", "référence officielle de face", "Mira"),
        (
            "@Image2",
            a["mira_left"],
            "auto",
            "canonical",
            "vue la plus proche du trois-quarts gauche",
            "Mira",
        ),
        ("@Image3", a["zoe_front"], "auto", "approved", "référence officielle de face", "Zoé"),
        ("@Image4", str(sketch.id), "manual", "temporary", "déposée dans le prompt", None),
        # The complement, while 2 places stay free (config/lab_presets.yaml, margin).
        ("@Image5", a["mira_right"], "auto", "canonical", "autre angle approuvé", "Mira"),
    ]
    assert (
        plan["prompt"]
        == "Mira (@Image1 @Image2 @Image5) hands a cup to Zoé (@Image3), like @Image4. "
        "Mira and Zoé are different people: give each only the face, hair, build and clothes of "
        "their own reference images."
    )
    assert plan["limits"] == {"images": 10, "videos": 0, "audios": 0}
    assert (plan["camera_preset"], plan["planner_version"]) == ("three_quarter_left", "rules-1-lab")
    assert plan["problems"] == []
    assert plan["references"][0]["asset"]["width"] == 512  # drawn at its real ratio

    edit = await api.post(
        "/references/plan",
        json={
            "universe_id": w.universe_id,
            "prompt_doc": doc,
            "backend_id": "fake.image",
            "operator": "edit",
        },
    )
    assert edit.json()["limits"]["images"] == 9  # the source is the first input image
    assert edit.json()["camera_preset"] == "front"


async def test_overrides_and_pinned_imports_join_the_plan(
    db: Database, api: httpx.AsyncClient
) -> None:
    w = await world(db, api)
    imported = await asset(db)
    exploration = (
        await api.post(
            f"/universes/{w.universe_id}/explorations",
            json={
                "kind": "character",
                "entity_id": w.mira["id"],
                "brief": {"asset_ids": [str(imported.id)]},
            },
            headers=key(),
        )
    ).json()
    async with db.session() as s:
        candidate = await s.get(models.Asset, w.assets["mira_candidate"])
        assert candidate is not None
    added = {
        "asset_id": str(candidate.id),
        "sha256": candidate.sha256,
        "media": "image",
        "role": "identity",
        "entity": {"entity_id": w.mira["id"], "slug": w.mira["slug"]},
        "label": "Mira, candidate",
        "reason": "ajoutée à la main",
    }
    r = await api.post(
        "/references/plan",
        json={
            "universe_id": w.universe_id,
            "prompt_doc": {"segments": [mention(w.mira, "Mira"), text(" waves")]},
            "backend_id": "fake.image",
            "exploration_id": exploration["id"],
            "overrides": [
                {"op": "remove", "target_asset_id": str(w.assets["mira_left"])},
                {"op": "add", "item": added},
            ],
        },
    )
    assert r.status_code == 200, r.text
    refs = [
        (x["reference"]["item"]["asset_id"], x["reference"]["source"], x["reference"]["scope"])
        for x in r.json()["references"]
    ]
    assert refs == [
        (str(w.assets["mira_front"]), "auto", "canonical"),
        (str(imported.id), "pinned", "temporary"),
        (str(w.assets["mira_right"]), "auto", "canonical"),  # the complement
        (str(w.assets["mira_candidate"]), "manual", "candidate"),  # what the server knows
    ]

    forged = {**added, "sha256": "0" * 64}
    bad = await api.post(
        "/references/plan",
        json={
            "universe_id": w.universe_id,
            "prompt_doc": {"segments": [text("a cup")]},
            "backend_id": "fake.image",
            "overrides": [{"op": "add", "item": forged}],
        },
    )
    assert bad.status_code == 422 and bad.json()["field"] == "overrides"
    unknown = await api.post(
        "/references/plan",
        json={
            "universe_id": w.universe_id,
            "prompt_doc": {"segments": [text("a cup")]},
            "backend_id": "fake.image",
            "camera_preset": "drone",
        },
    )
    assert unknown.status_code == 422 and unknown.json()["field"] == "camera_preset"
    stranger = {"id": str(uuid.uuid4()), "slug": "nobody"}
    missing = await api.post(
        "/references/plan",
        json={
            "universe_id": w.universe_id,
            "prompt_doc": {"segments": [mention(stranger, "Nobody")]},
            "backend_id": "fake.image",
        },
    )
    assert missing.status_code == 422


async def test_a_video_starts_from_its_image_alone(db: Database, api: httpx.AsyncClient) -> None:
    """ST-37: sent beside the image, the sheets of whoever is in it would be pasted on it."""
    w = await world(db, api)
    picture, other = await asset(db), await asset(db)
    mira = [str(w.assets[k]) for k in ("mira_front", "mira_right")]

    async def plan(backend: str = "fake.video", **said: Any) -> dict[str, Any]:
        dropped = [{"kind": "ref", "asset_id": str(picture.id)}]
        body = {
            "universe_id": w.universe_id,
            "prompt_doc": {
                "segments": [*dropped, text(" "), mention(w.mira, "Mira"), text(" runs")]
            },
            "backend_id": backend,
        }
        r = await api.post("/references/plan", json={**body, **said})
        assert r.status_code == 200, r.text
        found: dict[str, Any] = r.json()
        return found

    def sent(planned: dict[str, Any]) -> list[tuple[str, str]]:
        items = [r["reference"]["item"] for r in planned["references"]]
        return [(i["asset_id"], i["role"]) for i in items]

    alone = await plan()
    assert sent(alone) == [(str(picture.id), "keyframe")]
    kept = "People, set, light and drawing stay as in the first picture until the last image."
    sharp = "The set stays sharp, never blurred."
    assert alone["prompt"] == f"@Image1 Mira runs. {kept} {sharp}" and alone["problems"] == []
    first = {"first_asset_id": str(picture.id), "last_asset_id": None}
    assert alone["opening"] == {**first, "alone": True, "left_out": ["Mira"]}

    # Her references too, if the person says so: the model is told which picture is the first.
    both = await plan(bring_references=True)
    assert sent(both)[0] == (str(picture.id), "keyframe")
    assert {i for i, _ in sent(both)[1:]} >= set(mira)
    assert both["prompt"].startswith("Open exactly on @Image1: this very picture")
    assert both["opening"] == {**first, "alone": False, "left_out": []}

    # Or an inspiration: the video starts otherwise, from her references.
    inspired = await plan(first_frame="none")
    assert inspired["opening"] is None
    assert (str(picture.id), "style") in sent(inspired) and mira[0] in dict(sent(inspired))
    # A change of a reference that no longer goes is not an error.
    changed = [{"op": "remove", "target_asset_id": mira[0]}]
    assert sent(await plan(overrides=changed)) == sent(alone)
    # The image taken away, she is there again.
    gone = await plan(overrides=[{"op": "remove", "target_asset_id": str(picture.id)}])
    assert gone["opening"] is None and mira[0] in dict(sent(gone))

    # An image imported beside it inspires the video, unless the person starts from that one.
    item = {"asset_id": str(other.id), "sha256": other.sha256, "media": "image", "role": "style"}
    beside = {"overrides": [{"op": "add", "item": {**item, "label": "x", "reason": "x"}}]}
    assert sent(await plan(**beside)) == [(str(picture.id), "keyframe"), (str(other.id), "style")]
    swapped = await plan(**beside, first_frame=str(other.id))
    assert sent(swapped) == [(str(other.id), "keyframe"), (str(picture.id), "style")]
    # Images are made as before.
    assert (await plan("fake.image"))["opening"] is None


async def test_a_rename_never_changes_the_stored_mention(
    db: Database, api: httpx.AsyncClient
) -> None:
    w = await world(db, api)
    doc = {"segments": [mention(w.zoe, "Zoé"), text(" in a yellow raincoat")]}
    plan = (
        await api.post(
            "/references/plan",
            json={"universe_id": w.universe_id, "prompt_doc": doc, "backend_id": "fake.image"},
        )
    ).json()
    exploration = (
        await api.post(
            f"/universes/{w.universe_id}/explorations",
            json={"kind": "character", "entity_id": w.zoe["id"]},
            headers=key(),
        )
    ).json()
    references = [x["reference"] for x in plan["references"]]
    # The client claims more than it may: the server rescopes every reference.
    claimed = [{**ref, "scope": "canonical"} for ref in references]
    r = await api.post(
        "/generations",
        json={
            "exploration_id": exploration["id"],
            "prompt_doc": doc,
            "spec_draft": {
                "media": "image",
                "operator": "generate",
                "backend_id": "fake.image",
                "prompt": plan["prompt"],
                "params": {"size": "512x512"},
                "references": claimed,
            },
        },
        headers=key(),
    )
    assert r.status_code == 202, r.text
    gid = r.json()["id"]
    detail = (await api.get(f"/generations/{gid}")).json()
    assert detail["prompt"] == "Zoé (@Image1) in a yellow raincoat"
    assert [x["scope"] for x in detail["spec"]["references"]] == ["approved"]
    assert [x["source"] for x in detail["spec"]["references"]] == ["auto"]

    renamed = await api.patch(f"/entities/{w.zoe['id']}", json={"name": "Zoé Martin"})
    assert renamed.status_code == 200, renamed.text
    again = (
        await api.post(
            "/references/plan",
            json={"universe_id": w.universe_id, "prompt_doc": doc, "backend_id": "fake.image"},
        )
    ).json()
    assert again["prompt"] == "Zoé Martin (@Image1) in a yellow raincoat"
    assert again["prompt_doc"]["segments"][0]["label"] == "Zoé Martin"
    stored = (await api.get(f"/generations/{gid}")).json()
    assert stored["prompt_doc"]["segments"][0]["label"] == "Zoé"  # as it was typed
    assert stored["prompt_doc"]["segments"][0]["entity"]["entity_id"] == w.zoe["id"]


async def test_camera_presets_are_listed_default_first(api: httpx.AsyncClient) -> None:
    presets = (await api.get("/references/camera-presets")).json()
    assert presets[0] == {"id": "front", "label": "face", "yaw": 0}
    assert {"id": "three_quarter_left", "label": "trois-quarts gauche", "yaw": -45} in presets
