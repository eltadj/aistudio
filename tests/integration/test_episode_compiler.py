"""M4-04 and M4-06: an episode compiled on the canon of its branch.

Acceptance: a person's change of references invalidates its clip alone; a capsule published
for episode 20 changes nothing in episode 19; a changed line invalidates its clip and what
comes from it, nothing else.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService, ObjectStore
from studio_core.buildgraph import BuildGraph, line_node
from studio_core.config import load_lab_presets, load_production_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ir import CapsuleManifest, EntityRef, Placement, ShotContract, ShotIR, story_pos
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import ReferenceOverride
from studio_core.lab.capsule_build import manifest_bytes
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import (
    CapsuleVersionPublished,
    ConditionChanged,
    EntityCreated,
    EventOp,
    OutfitChanged,
)
from studio_core.ledger.store import MAIN, EventStore, create_universe
from studio_core.media.fingerprint import band_values, fingerprint_png
from studio_core.production.compile import CompiledUnit, EpisodeCompiler
from tests.factories import grouping, shot, story
from tests.integration.conftest import CONFIG, Lab
from tests.integration.test_references_api import asset, key, reference

pytestmark = pytest.mark.integration


@dataclass
class Studio:
    """Mira and Gus in the laundromat, in the canon, their images approved and published."""

    db: Database
    lab: Lab
    store: ObjectStore
    universe_id: uuid.UUID
    refs: dict[str, EntityRef]
    images: dict[str, uuid.UUID]
    together: int = 1  # how many shots a clip may hold

    def assets(self, s: Any) -> AssetService:
        return AssetService(s, self.store, self.lab.app.state.assets_config, presign_ttl_s=60)

    def compiler(self, s: Any) -> EpisodeCompiler:
        return EpisodeCompiler(
            s,
            assets=self.assets(s),
            backends=self.lab.pool(),
            lab=load_lab_presets(CONFIG).references,
            production=grouping(load_production_config(CONFIG), self.together),
        )

    async def compile(self, episode_id: uuid.UUID) -> list[CompiledUnit]:
        async with self.db.session() as s:
            return await self.compiler(s).compile(episode_id)

    async def draw(self) -> None:
        """Official images with a file, for what looks at them."""
        a = models.Asset
        async with self.db.session() as s:
            rows = await s.scalars(select(a).where(a.id.in_(self.images.values())))
            for n, row in enumerate(rows):
                colour = (40 * n % 256, 90, 160)
                image = fingerprint_png(90, 160, colour, band_values(n, "abcdef" * 11))
                await self.store.put_bytes(row.storage_key, image, content_type="image/png")

    async def apply(self, *ops: EventOp) -> None:
        async with self.db.session() as s:
            cs = await ChangeSetService(s).propose(
                self.universe_id, MAIN, list(ops), author_kind="human", author="t", summary="t"
            )
            assert cs.status == "applied", cs.validation

    async def publish(self, slug: str, version: int, episode: int, *images: str) -> None:
        """A capsule version with these images, the first one its anchor, from this episode."""
        ref = self.refs[slug]
        async with self.db.session() as s:
            rows = {
                a.id: a
                for a in await s.scalars(
                    select(models.Asset).where(models.Asset.id.in_(self.images.values()))
                )
            }
            manifest = CapsuleManifest(
                entity=ref,
                version=version,
                items=[
                    ReferenceItem(
                        asset_id=self.images[i],
                        sha256=rows[self.images[i]].sha256,
                        media="image",
                        role=RefRole.IDENTITY,
                        entity=ref,
                        label=i,
                        reason="capsule",
                    )
                    for i in images
                ],
                anchors=[self.images[images[0]]],
            )
            stored = await self.assets(s).put(
                manifest_bytes(manifest), kind="json", mime="application/json", analyze=False
            )
        await self.apply(
            EventOp(
                subject_id=ref.entity_id,
                story_pos=story_pos(episode),
                event=CapsuleVersionPublished(
                    entity_id=ref.entity_id, version=version, manifest_sha256=stored.asset.sha256
                ),
            )
        )

    async def episode(self, number: int, shots: list[ShotIR]) -> uuid.UUID:
        """An episode on its own branch, opened now."""
        async with self.db.session() as s:
            await EventStore(s).create_branch(self.universe_id, f"ep-{number}")
            series = await s.scalar(
                select(models.Series).where(models.Series.universe_id == self.universe_id)
            )
            if series is None:
                series = models.Series(universe_id=self.universe_id, slug="s", name="S")
                s.add(series)
                await s.flush()
            episode = models.Episode(
                series_id=series.id,
                number=number,
                branch=f"ep-{number}",
                story_ir=story(number).model_dump(mode="json"),
            )
            s.add(episode)
            await s.flush()
            s.add_all(
                models.Shot(
                    episode_id=episode.id,
                    key=x.shot_id,
                    ordinal=n,
                    shot_ir=x.model_dump(mode="json"),
                )
                for n, x in enumerate(shots, start=1)
            )
            return episode.id

    def shot(self, n: int, *who: str, episode: int = 14, **changes: Any) -> ShotIR:
        """Five seconds of these people, Mira saying her line when she is there."""
        base = shot(n, episode=episode)
        line = base.dialogue[0].model_copy(
            update={"line_id": f"l{n}", "speaker": self.refs["mira"], "text": f"Line {n}."}
        )
        return base.model_copy(
            update={
                "location": self.refs["laundromat"],
                "placements": [Placement(entity=self.refs[w]) for w in who],
                "dialogue": [line] if "mira" in who else [],
                "contract": ShotContract(),
                **changes,
            }
        )


@pytest.fixture
async def studio(lab: Lab, db: Database, object_store: ObjectStore) -> Studio:
    refs = {
        slug: EntityRef(entity_id=uuid.uuid4(), slug=slug) for slug in ("mira", "gus", "laundromat")
    }
    kinds = {"mira": "character", "gus": "creature", "laundromat": "location"}
    async with db.session() as s:
        universe = await create_universe(s, slug=f"moon-{uuid.uuid4().hex[:6]}", name="Moon")
        universe_id = universe.id
    made = Studio(db, lab, object_store, universe_id, refs, {})
    await made.apply(
        *(
            EventOp(
                subject_id=ref.entity_id,
                story_pos=0,
                event=EntityCreated(kind=kinds[slug], slug=slug, name=slug.title()),  # type: ignore[arg-type]
            )
            for slug, ref in refs.items()
        ),
        EventOp(
            subject_id=refs["mira"].entity_id,
            story_pos=story_pos(12, 3),
            event=ConditionChanged(condition="bandage", body_part="hand", side="left"),
        ),
        EventOp(
            subject_id=refs["gus"].entity_id,
            story_pos=story_pos(1),
            event=OutfitChanged(outfit_slug="apron"),
        ),
    )
    mira, gus, place = (refs[x].entity_id for x in ("mira", "gus", "laundromat"))
    made.images.update(
        front=await reference(db, mira, yaw=0, role="anchor", anchor=True, name="front"),
        left=await reference(db, mira, yaw=-45, name="left"),
        new_front=await reference(db, mira, yaw=0, role="view", name="new_front"),
        gus=await reference(db, gus, yaw=0, role="anchor", anchor=True, name="gus"),
        place=await reference(db, place, yaw=None, role="anchor", anchor=True, name="place"),
    )
    await made.publish("mira", 1, 0, "front", "left")
    return made


def images(unit: CompiledUnit) -> list[uuid.UUID]:
    return [i.asset_id for i in unit.plan.package.items]


async def test_an_episode_becomes_clips_with_their_contracts_and_references(
    studio: Studio,
) -> None:
    shots = [
        studio.shot(1, "gus"),
        studio.shot(2, "gus", "mira"),
        *(studio.shot(n, "mira", duration_s=11.0) for n in range(3, 6)),
    ]
    episode = await studio.episode(14, shots)
    studio.together = 5  # several shots in a clip, as before ST-37
    first, second = await studio.compile(episode)
    assert (first.row.key, first.unit.shot_ids) == (
        "ep14.uA",
        ["ep14.sh01", "ep14.sh02", "ep14.sh03"],
    )
    assert (first.unit.duration_s, second.unit.duration_s) == (21, 22)
    # Mira is on screen the longest: her official image first, then Gus, then the place.
    pictures = studio.images
    assert images(first) == [
        pictures["front"],
        pictures["left"],
        pictures["gus"],
        pictures["place"],
    ]
    assert pictures["new_front"] not in images(first)  # approved, not published yet
    assert {p.code for p in first.plan.problems} == {"no_detail", "no_outfit_image", "no_voice"}
    assert "Mira: bandage on the left hand." in first.spec.prompt
    assert "Gus: wearing apron." in first.spec.prompt
    assert "Setting: Laundromat @Image4, night." in first.spec.prompt
    async with studio.db.session() as s:
        rows = list(
            await s.scalars(
                select(models.Shot)
                .where(models.Shot.episode_id == episode)
                .order_by(models.Shot.ordinal)
            )
        )
    assert [
        any(p["value"] == "bandage:left_hand" for p in r.shot_ir["contract"]["invariants"])
        for r in rows
    ] == [False, True, True, True, True]

    # Compiled again: the same rows, the same keys, nothing to make again.
    again = await studio.compile(episode)
    assert [(c.row.id, c.row.cache_key, c.row.status) for c in again] == [
        (c.row.id, c.row.cache_key, "pending") for c in (first, second)
    ]


async def test_a_changed_line_invalidates_its_clip_and_what_comes_from_it(
    studio: Studio,
) -> None:
    episode = await studio.episode(
        14, [studio.shot(n, "mira", duration_s=11.0) for n in range(1, 7)]
    )
    studio.together = 5
    before = await studio.compile(episode)
    assert [c.unit.shot_ids for c in before] == [
        ["ep14.sh01", "ep14.sh02"],
        ["ep14.sh03", "ep14.sh04"],
        ["ep14.sh05", "ep14.sh06"],
    ]
    line = before[1].unit.shots[0].dialogue[0]

    async with studio.db.session() as s:
        graph = BuildGraph(s)
        hit = await graph.invalidate(line_node(line).key)
        assert [a.kind for a in hit] == ["unit", "shot", "shot", "episode"]
        assert hit[0].cache_key == before[1].row.cache_key
        assert {a.inputs["unit"] for a in hit if a.kind == "shot"} == {before[1].row.cache_key}
        only = await graph.invalidate(line_node(line).key, kinds=["unit"])
        assert [a.cache_key for a in only] == [before[1].row.cache_key]

    # The three clips are made; then the line of shot 3 is rewritten.
    clips = [await asset(studio.db) for _ in before]
    async with studio.db.session() as s:
        for c, clip in zip(before, clips, strict=True):
            await keep(s, c, clip)
        row = await s.scalar(
            select(models.Shot).where(
                models.Shot.episode_id == episode, models.Shot.key == "ep14.sh03"
            )
        )
        assert row is not None
        said = line.model_copy(update={"text": "Another line."})
        old = ShotIR.model_validate(row.shot_ir)
        row.shot_ir = old.model_copy(update={"dialogue": [said]}).model_dump(mode="json")
    after = await studio.compile(episode)
    assert [a.row.cache_key == b.row.cache_key for a, b in zip(after, before, strict=True)] == [
        True,
        False,
        True,
    ]
    assert [c.row.status for c in after] == ["approved", "pending", "approved"]
    assert [c.row.id for c in after] == [c.row.id for c in before]

    # The first words come back: the clip made for them is found, nothing is paid twice.
    async with studio.db.session() as s:
        row = await s.get_one(models.Shot, row.id)
        row.shot_ir = old.model_dump(mode="json")
    back = await studio.compile(episode)
    assert [c.row.status for c in back] == ["approved"] * 3
    async with studio.db.session() as s:
        graph = BuildGraph(s)
        found = await graph.lookup([c.row.cache_key for c in back])
        assert list(found.values()) != [] and found[back[1].row.cache_key] == clips[1].id
        await graph.forget(back[1].row.cache_key)  # its take is refused
        assert back[1].row.cache_key not in await graph.lookup([back[1].row.cache_key])


async def test_the_same_request_in_another_episode_is_not_a_clip_chosen_there(
    studio: Studio,
) -> None:
    """What a person kept in an episode decides nothing in the next one, even when the two ask
    the model for the very same thing."""
    first = await studio.episode(14, [studio.shot(1, "mira")])
    [kept] = await studio.compile(first)
    clip = await asset(studio.db)
    async with studio.db.session() as s:
        await keep(s, kept, clip)
    again = await studio.episode(15, [studio.shot(1, "mira", episode=15)])
    [other] = await studio.compile(again)
    assert other.row.cache_key == kept.row.cache_key
    assert other.row.status == "pending"
    [still] = await studio.compile(first)
    assert still.row.status == "approved"


async def keep(s: AsyncSession, made: CompiledUnit, clip: models.Asset) -> None:
    """A take of this clip, kept by a person."""
    unit = await s.get_one(models.GenerationUnit, made.row.id)
    episode = await s.get_one(models.Episode, unit.episode_id)
    series = await s.get_one(models.Series, episode.series_id)
    generation = models.Generation(
        universe_id=series.universe_id,
        episode_id=episode.id,
        media="video",
        operator="generate",
        backend_id="fake.video",
        model="fake",
        spec={},
        status="completed",
        created_by="t@example.com",
    )
    s.add(generation)
    await s.flush()
    s.add_all(
        [
            models.GenerationOutput(generation_id=generation.id, index=0, asset_id=clip.id),
            models.Take(
                unit_id=unit.id,
                generation_id=generation.id,
                status="accepted",
                cache_key=made.node.key,
            ),
        ]
    )
    unit.status = "approved"
    await BuildGraph(s).made(made.node, clip.id)


async def test_a_capsule_of_episode_20_leaves_episode_19_alone(studio: Studio) -> None:
    await studio.publish("mira", 2, 20, "new_front")
    ep19 = await studio.episode(19, [studio.shot(1, "mira", episode=19)])
    ep20 = await studio.episode(20, [studio.shot(1, "mira", episode=20)])
    [early] = await studio.compile(ep19)
    [late] = await studio.compile(ep20)
    assert images(early)[:2] == [studio.images["front"], studio.images["left"]]
    assert images(late)[0] == studio.images["new_front"]
    assert studio.images["front"] not in images(late)

    # Published once the branch is open, a version is not of that episode.
    await studio.publish("mira", 3, 0, "left")
    [same] = await studio.compile(ep19)
    assert same.row.cache_key == early.row.cache_key


async def test_a_persons_references_change_their_clip_alone_and_stay(studio: Studio) -> None:
    episode = await studio.episode(
        14, [studio.shot(n, "mira", duration_s=11.0) for n in range(1, 3)]
    )
    before = await studio.compile(episode)
    unit = before[1].row.id
    extra = await asset(studio.db)
    front = studio.images["front"]
    overrides = [
        ReferenceOverride(op="remove", target_asset_id=studio.images["left"]),
        ReferenceOverride(
            op="add",
            item=ReferenceItem(
                asset_id=extra.id,
                sha256=extra.sha256,
                media="image",
                role=RefRole.IDENTITY,
                entity=studio.refs["mira"],
                label="Mira, my drawing",
                reason="ajoutée à la main",
            ),
        ),
    ]
    api, path = studio.lab.api, f"/generation-units/{unit}/reference-overrides"
    body = {"overrides": [o.model_dump(mode="json") for o in overrides]}
    r = await api.put(path, json=body, headers=key())
    assert r.status_code == 200, r.text
    out = r.json()
    sources = {x["asset"]["id"]: x["reference"]["source"] for x in out["references"]}
    assert sources == {
        str(front): "auto",
        str(studio.images["place"]): "auto",
        str(extra.id): "manual",
    }
    assert out["references"][-1]["tag"] == "@Image3" and "@Image3" in out["prompt"]
    assert out["references"][0]["entity_name"] == "Mira"
    assert out["shots"] == ["ep14.sh02"] and out["duration_s"] == 11
    assert out["estimate"]["estimated_usd"] == pytest.approx(11 * 0.05)
    assert out["estimate"]["caps"][0]["scope"] == "episode"

    # Its clip has another key; the other one has not moved, and both survive a compilation.
    after = await studio.compile(episode)
    assert after[0].row.cache_key == before[0].row.cache_key
    assert after[1].row.cache_key == out["cache_key"] != before[1].row.cache_key
    assert (await api.get(f"/generation-units/{unit}")).json() == out

    # What cannot be sent is refused; what the model cannot take is said before the launch.
    unknown = overrides[1].model_copy(
        update={
            "item": overrides[1].item.model_copy(update={"sha256": "0" * 64})  # type: ignore[union-attr]
        }
    )
    r = await api.put(path, json={"overrides": [unknown.model_dump(mode="json")]}, headers=key())
    assert r.status_code == 422, r.text
    crowd = []
    for _ in range(20):
        row = await asset(studio.db)
        item = overrides[1].item.model_copy(  # type: ignore[union-attr]
            update={"asset_id": row.id, "sha256": row.sha256}
        )
        crowd.append(ReferenceOverride(op="add", item=item).model_dump(mode="json"))
    full = (await api.put(path, json={"overrides": crowd}, headers=key())).json()
    assert full["estimate"] is None
    assert [p["code"] for p in full["problems"] if p["blocking"]] == ["over_limit"]

    # Taken back, the clip is the one of before.
    r = await api.put(path, json={"overrides": []}, headers=key())
    assert r.json()["cache_key"] == before[1].row.cache_key
    missing = await api.get(f"/generation-units/{uuid.uuid4()}")
    assert missing.status_code == 404
