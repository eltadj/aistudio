"""M2-04: reference index. nearest_views by angle and outfit, pgvector search, embedding."""

from __future__ import annotations

import hashlib
import math
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from studio_core.assets import (
    EMBEDDING_DIM,
    Actor,
    AssetService,
    CapsuleService,
    FakeEmbedder,
    ReferenceIndex,
    S3ObjectStore,
)
from studio_core.config import AssetsConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ledger.seed import load_spec, seed_universe

pytestmark = pytest.mark.integration

SPEC = load_spec(Path("config/demo/moon_laundromat.yaml"))
HUMAN = Actor("human", "creator@example.com")
ROLES = ("anchor", "view", "expression", "outfit", "detail")


def basis(i: int) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[i] = 1.0
    return v


async def mira_id(db: Database) -> uuid.UUID:
    async with db.session() as s:
        await seed_universe(s, SPEC)
        return (
            await s.execute(select(models.Entity.id).where(models.Entity.slug == "mira"))
        ).scalar_one()


async def reference(
    db: Database,
    entity: uuid.UUID,
    *,
    yaw: int | None,
    role: str = "view",
    outfit: str | None = None,
    pitch: int | None = None,
    anchor: bool = False,
    approve: bool = True,
) -> uuid.UUID:
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    async with db.session() as s:
        asset = models.Asset(
            sha256=sha, kind="image", mime="image/png", bytes=10, storage_key=f"cas/{sha}.png"
        )
        s.add(asset)
        await s.flush()
        svc = CapsuleService(s)
        item = await svc.add(
            entity,
            asset.id,
            role=role,
            actor=HUMAN,
            view_yaw=yaw,
            view_pitch=pitch,
            outfit_slug=outfit,
        )
        if approve:
            await svc.approve(item.id, actor=HUMAN, anchor=anchor)
        return item.id


async def test_nearest_views_by_angle(db: Database) -> None:
    mira = await mira_id(db)
    front = await reference(db, mira, yaw=0, anchor=True)
    q45 = await reference(db, mira, yaw=45)
    right = await reference(db, mira, yaw=90)
    back = await reference(db, mira, yaw=180)
    back_left = await reference(db, mira, yaw=-135)
    high_right = await reference(db, mira, yaw=90, pitch=40)
    await reference(db, mira, yaw=100, approve=False)  # candidate: ignored
    await reference(db, mira, yaw=None)  # no angle: ignored
    await reference(db, mira, yaw=95, role="expression")  # not a view role

    async with db.session() as s:
        index = ReferenceIndex(s)

        async def nearest(yaws: list[int], **kw: object) -> list[uuid.UUID]:
            return [i.id for i in await index.nearest_views(mira, yaws, **kw)]  # type: ignore[arg-type]

        assert await nearest([80]) == [right]  # eye level beats the high angle at 90°
        assert await nearest([170]) == [back]
        assert await nearest([-100]) == [back_left]
        assert await nearest([350]) == [front]
        # Several cameras: distance to the closest one.
        assert await nearest([10, 100], limit=3) == [front, right, high_right]
        assert await nearest([5], exclude={front}) == [q45]
        # At equal angle and pitch the anchor comes first.
        assert await nearest([90], limit=10, roles=("view",)) == [
            right,
            high_right,
            q45,
            front,
            back,
            back_left,
        ]
        assert await nearest([]) == []


async def test_outfit_never_leaks(db: Database) -> None:
    mira = await mira_id(db)
    neutral_front = await reference(db, mira, yaw=0, anchor=True)
    neutral_side = await reference(db, mira, yaw=80)
    coat_side = await reference(db, mira, yaw=100, outfit="yellow-raincoat")
    coat_front = await reference(db, mira, yaw=10, outfit="yellow-raincoat", anchor=True)

    async with db.session() as s:
        index = ReferenceIndex(s)
        coat = await index.nearest_views(mira, [85], outfit="yellow-raincoat")
        assert [i.id for i in coat] == [coat_side]
        # No item in that outfit: outfit-neutral items only, never the raincoat.
        pajamas = await index.nearest_views(mira, [95], outfit="pajamas", limit=5)
        assert [i.id for i in pajamas] == [neutral_side, neutral_front]
        # Without an outfit every view competes.
        assert [i.id for i in await index.nearest_views(mira, [95])] == [coat_side]

        assert [i.id for i in await index.anchors(mira, outfit="yellow-raincoat")] == [coat_front]
        assert [i.id for i in await index.anchors(mira, outfit="pajamas")] == [neutral_front]
        assert [i.id for i in await index.anchors(mira, limit=1)] == [neutral_front]


async def test_embed_pending_and_vector_search(db: Database, object_store: S3ObjectStore) -> None:
    mira = await mira_id(db)
    pictures = {name: f"png:{name}".encode() for name in ("front", "back", "side", "pose", "old")}
    pinned = {
        hashlib.sha256(pictures["front"]).hexdigest(): basis(0),
        hashlib.sha256(pictures["back"]).hexdigest(): basis(1),
        hashlib.sha256(pictures["side"]).hexdigest(): [1.0, 1.0] + [0.0] * (EMBEDDING_DIM - 2),
        hashlib.sha256(pictures["pose"]).hexdigest(): basis(2),
    }
    fake = FakeEmbedder(model="fake-dino", vectors=pinned)
    async with db.session() as s:
        assets = AssetService(
            s, object_store, AssetsConfig(max_upload_bytes=1024), presign_ttl_s=60
        )
        caps = CapsuleService(s)
        ids: dict[str, uuid.UUID] = {}
        for name, data in pictures.items():
            asset = (await assets.put(data, mime="image/png")).asset
            ids[name] = (await caps.add(mira, asset.id, role="view", actor=HUMAN, view_yaw=0)).id
        voice = (await assets.put(b"RIFF-wav", mime="audio/wav")).asset
        await caps.add(mira, voice.id, role="voice", actor=HUMAN)
        await caps.approve(ids["front"], actor=HUMAN, anchor=True)
        await caps.approve(ids["back"], actor=HUMAN, anchor=True)
        await caps.approve(ids["side"], actor=HUMAN)
        await caps.retire(ids["old"], actor=HUMAN, reason="off-model")  # pose stays candidate

    async with db.session() as s:
        index = ReferenceIndex(s)
        # Candidates are embedded too (the drift guard needs their vector); retired and
        # non-image references are not.
        assert await index.embed_pending(fake, object_store, roles=ROLES, batch_size=2) == 4
        assert await index.embed_pending(fake, object_store, roles=ROLES) == 0
        assert fake.calls == [2, 2]

    async with db.session() as s:
        index = ReferenceIndex(s)
        item = await s.get(models.CapsuleItem, ids["side"])
        assert item is not None and item.embedding_model == "fake-dino"
        assert math.isclose(float(item.embedding[0]), 1 / math.sqrt(2), rel_tol=1e-6)  # type: ignore[index]

        matches = await index.similar(basis(0), model="fake-dino", entity_id=mira, limit=3)
        # Approved items only, closest first.
        assert [m.item.id for m in matches] == [ids["front"], ids["side"], ids["back"]]
        assert [round(m.similarity, 4) for m in matches] == [1.0, 0.7071, 0.0]
        assert await index.similar(basis(0), model="another-model") == []

        # Centroid of the anchors (front, back) is (e0 + e1) / √2.
        side = await index.anchor_similarity(mira, [1.0, 1.0] + [0.0] * 1022, model="fake-dino")
        assert side is not None and math.isclose(side, 1.0, rel_tol=1e-6)
        front = await index.anchor_similarity(mira, basis(0), model="fake-dino")
        assert front is not None and math.isclose(front, 1 / math.sqrt(2), rel_tol=1e-6)
        other = await index.anchor_similarity(mira, basis(5), model="fake-dino")
        assert other is not None and abs(other) < 1e-6
        assert await index.anchor_similarity(mira, basis(0), model="another-model") is None

    # A new embedding model re-embeds every live image reference.
    async with db.session() as s:
        newer = FakeEmbedder(model="fake-dino-v2")
        assert await ReferenceIndex(s).embed_pending(newer, object_store, roles=ROLES) == 4
