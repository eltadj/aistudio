"""M9-04: the studio learns the faces of a universe from the clips a person decided on, once a
week, and its checks see through what it learned."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from sqlalchemy import select, update

from studio_core.db import models
from studio_core.learning.heads import FaceLearning, Heads, ready
from studio_core.learning.identity_head import Figure, train
from studio_core.perception.identity import Look, Sought, Track
from tests.integration.test_episode_compiler import Studio
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import Desk
from tests.integration.test_episodes_api import desk as desk
from tests.integration.test_learning import History
from tests.integration.test_repairs import Bench
from tests.integration.test_repairs import bench as bench

pytestmark = pytest.mark.integration
SIZE = 1024
MODEL = "night-eyes"


class Eyes:
    """An embedder and a tracker to whom who somebody is weighs little, and the light a lot."""

    model = MODEL
    usd_per_image = 0.0

    def __init__(self) -> None:
        dice = np.random.default_rng(7)
        axes = np.linalg.qr(dice.normal(size=(SIZE, 24)))[0].T
        self.faces, self.lights, self.dice = axes[:8], axes[8:], dice
        self.people = {n: 0.55 * dice.normal(size=8) @ self.faces for n in ("mira", "gus")}
        self.shown = {"mira": "mira", "gus": "gus"}  # whose face each of them has on screen

    def light(self) -> Any:
        return 1.1 * self.dice.normal(size=16) @ self.lights

    def of(self, name: str, light: Any) -> list[float]:
        found = self.people[name] + light + 0.02 * self.dice.normal(size=SIZE)
        return [float(x) for x in found]

    # -------------------------------------------------------------- the tracker
    def price(self, seconds: float) -> float:
        return 0.0

    async def tracks(self, clip: Path, sought: Sequence[Sought]) -> list[Track]:
        light = self.light()
        return [
            Track(
                n,
                [
                    Look(t / 4, (0.2 + 0.4 * n, 0.3, 0.2, 0.5), self.of(self.shown[p.slug], light))
                    for t in range(40)
                ],
                0.9,
                p.entity_id,
            )
            for n, p in enumerate(sought)
        ]

    # -------------------------------------------------------------- the embedder
    async def embed(self, images: Sequence[bytes]) -> list[list[float]]:
        return [self.of("mira", self.light()) for _ in images]


async def _anchors(studio: Studio, eyes: Eyes) -> dict[str, list[list[float]]]:
    """The official images, as these eyes see them."""
    c = models.CapsuleItem
    seen: dict[str, list[list[float]]] = {}
    async with studio.db.session() as s:
        of = {ref.entity_id: slug for slug, ref in studio.refs.items()}
        for item in await s.scalars(select(c).where(c.is_anchor)):
            slug = of[item.entity_id]
            item.embedding_model = MODEL
            item.embedding = eyes.of(slug if slug in eyes.people else "mira", eyes.light())
            seen.setdefault(slug, []).append(list(item.embedding))
    return seen


async def _figures(studio: Studio, eyes: Eyes, takes: Sequence[uuid.UUID], each: int = 8) -> None:
    async with studio.db.session() as s:
        for take_id in takes:
            for slug in ("mira", "gus"):
                light = eyes.light()
                s.add_all(
                    models.IdentityFigure(
                        take_id=take_id,
                        entity_id=studio.refs[slug].entity_id,
                        at_ms=250 * n,
                        model=MODEL,
                        vector=eyes.of(slug, light),
                    )
                    for n in range(each)
                )


async def test_a_universe_learns_its_faces(desk: Desk) -> None:
    """Acceptance M9-04: tried on clips it has not seen, it does better than the vectors alone,
    and it is learned again a week later."""
    eyes, history, now = Eyes(), History(desk), datetime.now(UTC)
    desk.deps.embedder = desk.studio.lab.app.state.embedder = eyes
    await _anchors(desk.studio, eyes)
    unit = (await history.units(1))[0]
    kept = [await history.take(unit, 0.9, "accept") for _ in range(26)]
    await _figures(desk.studio, eyes, kept[:20])
    learning = FaceLearning(desk.deps)
    assert await learning.learn(now) == []  # 160 images of each: not enough yet
    faces = (await desk.ok("GET", "/learning"))["faces"]
    assert faces["needed"] == 200 and faces["measured"] is False
    [universe] = faces["universes"]
    assert universe["people"] == [
        {"name": "Gus", "figures": 160},
        {"name": "Mira", "figures": 160},
    ]
    assert universe["lesson"] is None

    await _figures(desk.studio, eyes, kept[20:])
    assert await learning.learn(now) == [desk.studio.universe_id]
    [universe] = (await desk.ok("GET", "/learning"))["faces"]["universes"]
    lesson = universe["lesson"]
    assert lesson["active"] and lesson["mistakes_after"] < lesson["mistakes_before"]
    # Once a week, not every night.
    assert await learning.learn(now + timedelta(days=6)) == []
    assert await learning.learn(now + timedelta(days=8)) == [desk.studio.universe_id]


async def test_only_decisions_say_who_is_who(desk: Desk) -> None:
    """A clip nobody decided on says nothing; one refused for a face says « this is not her »,
    where the studio had seen it; a defect that was none is a good image."""
    eyes, history = Eyes(), History(desk)
    await _anchors(desk.studio, eyes)
    unit = (await history.units(1))[0]
    mira = str(desk.studio.refs["mira"].entity_id)
    kept = await history.take(unit, 0.9, "accept")
    waiting = await history.take(unit, 0.9, status="needs_review")
    refused = await history.take(unit, 0.3, "reject", status="rejected")
    other = await history.take(unit, 0.3, "reject", status="rejected")  # for another reason
    mistaken = await history.take(unit, 0.6, "accept")
    await _figures(desk.studio, eyes, [kept, waiting, refused, other, mistaken], each=4)
    async with desk.studio.db.session() as s:
        for take_id, status in ((refused, "open"), (mistaken, "wontfix")):
            s.add(
                models.Defect(
                    take_id=take_id,
                    code="ID_DRIFT",
                    severity="high",
                    confidence=0.9,
                    t_start_ms=0,
                    t_end_ms=300,
                    description="Mira ne se ressemble plus.",
                    evidence={"entity_id": mira},
                    status=status,
                )
            )
    async with desk.studio.db.session() as s:
        found = await Heads(s).material(desk.studio.universe_id, MODEL, 400)
    said = [(f.group, f.right) for f in found.figures if f.who == mira]
    assert said.count((str(kept), True)) == said.count((str(mistaken), True)) == 4
    assert said.count((str(refused), False)) == 2  # at 0 and 250 ms
    assert len(said) == 10
    assert set(found.references) == {str(desk.studio.refs[p].entity_id) for p in ("mira", "gus")}
    assert desk.deps.learning is not None
    assert ready(found, desk.deps.learning.identity_head) is None


async def test_the_checks_see_through_what_was_learned(bench: Bench) -> None:
    """Whom the light alone made a stranger is known again, and somebody else's face is not."""
    studio, eyes = bench.studio, Eyes()
    bench.deps.tracker = bench.deps.embedder = eyes
    official = await _anchors(studio, eyes)

    take = await bench.film(studio.shot(1, "mira"), studio.shot(2, "mira", "gus"))

    async def faults() -> set[str]:
        """What the checks say of this clip, read again."""
        async with studio.db.session() as s:
            await s.execute(update(models.Take).values(status="stored"))
        await bench.play()
        found = {d.code for d in await bench.defects(take)}
        return found & {"ID_DRIFT", "ID_SWAP", "MISSING_ENTITY"}

    assert await faults()
    async with studio.db.session() as s:
        # The other eyes of the studio keep a head for this universe.
        names = {n: str(studio.refs[n].entity_id) for n in ("mira", "gus")}
        figures = [
            Figure(names[n], f"{n}-{clip}", eyes.of(n, light))
            for clip in range(12)
            for n in names
            for light in [eyes.light()]
            for _ in range(10)
        ]
        references = {i: official[n] for n, i in names.items()}
        assert bench.deps.learning is not None and bench.deps.qc is not None
        config = bench.deps.learning.identity_head
        made = train(figures, references, config, bench.deps.qc.identity)
        assert (await Heads(s).keep(studio.universe_id, MODEL, made)).active
    assert not await faults()
    # What it recognised is kept as the embedder saw it: the next lesson learns from it.
    async with studio.db.session() as s:
        kept = list(await s.scalars(select(models.IdentityFigure)))
    assert len(kept) == 3 * 8 and {len(k.vector) for k in kept} == {SIZE}
    eyes.shown["mira"] = "gus"
    assert await faults()
