"""M5-07: the key image of each shot, the temporary voices, the animatic. Acceptance: an MP4 is
produced with the fakes; another key image recompiles only its shot."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest

from services.worker.main import studio_deps
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.generation import RefRole
from studio_core.ir.lab import ReferenceOverride
from studio_core.ir.shot import ShotIR
from studio_core.lab.runner import GenerationRunner
from studio_core.production.storyboard import Storyboard, frame_size, total_usd
from studio_core.settings import Settings
from tests.conftest import make_settings
from tests.integration.test_episode_compiler import Studio
from tests.integration.test_episode_compiler import studio as studio

pytestmark = pytest.mark.integration


class Board:
    """An episode past its shot list, its storyboard made without Temporal."""

    def __init__(self, studio: Studio, settings: Settings) -> None:
        self.studio = studio
        self.deps: StudioDeps = studio_deps(settings, studio.db, studio.store)
        self.deps.backends = studio.lab.pool()
        self.episode_id = uuid.uuid4()

    async def open(self, *shots: ShotIR) -> None:
        self.episode_id = await self.studio.episode(14, list(shots))
        await self.status("blocking")
        await self.compile()

    async def status(self, status: str) -> None:
        async with self.studio.db.session() as s:
            (await s.get_one(models.Episode, self.episode_id)).status = status

    async def compile(self) -> dict[str, str]:
        """The key of each clip, by its key."""
        async with self.studio.db.session() as s:
            units = await self.deps.compiler(s).compile(self.episode_id)
            return {u.row.key: u.row.cache_key for u in units}

    async def plan(self) -> Storyboard:
        async with self.studio.db.session() as s:
            return await self.deps.storyboards(s).plan(self.episode_id)

    async def make(self, *shots: uuid.UUID) -> list[models.Generation]:
        """What is missing, or these shots again; each asked and finished."""
        async with self.studio.db.session() as s:
            boards = self.deps.storyboards(s)
            wanted = await boards.wanted(await boards.plan(self.episode_id), list(shots) or None)
            rows = await boards.launch(self.episode_id, wanted, by="creator@example.com")
        runner = GenerationRunner(self.deps)
        for row in rows:
            await runner.prepare(row.id)
            await runner.run(row.id)
            await runner.settle(row.id)
        return rows

    async def animatic(self) -> models.Asset:
        async with self.studio.db.session() as s:
            return await self.deps.storyboards(s).make_animatic(self.episode_id)


@pytest.fixture
def board(studio: Studio, migrated_url: str) -> Board:
    return Board(studio, make_settings(migrated_url))


def apart(studio: Studio, n: int, *who: str, **changes: Any) -> ShotIR:
    """A shot long enough to be a clip of its own."""
    return studio.shot(n, *who, duration_s=16, **changes)


async def test_the_fakes_give_an_animatic_of_the_script(board: Board, tmp_path: Path) -> None:
    studio = board.studio
    await board.open(
        studio.shot(1, "mira", duration_s=5),
        studio.shot(2, "gus", duration_s=2.5),
        studio.shot(3, "mira", "gus", duration_s=4),
    )
    planned = await board.plan()
    assert [c.made for c in planned.cards] == [None, None, None]
    first = planned.cards[0].still
    assert first.spec.media == "image"
    assert first.spec.prompt.startswith("One frame of an animated film: ")
    assert [r.item.asset_id for r in first.spec.references if r.item.entity] == [
        studio.images["front"],
        studio.images["left"],
        studio.images["place"],
    ]
    assert "@Image1" in first.spec.prompt
    assert [[s.speaker for s in c.sounds] for c in planned.cards] == [["Mira"], [], ["Mira"]]
    assert all(s.temporary and s.spec is not None for c in planned.cards for s in c.sounds)
    with pytest.raises(InvalidStateTransition):  # nothing to show yet
        await board.animatic()

    async with studio.db.session() as s:
        wanted = await board.deps.storyboards(s).wanted(planned)
    made = await board.make()
    assert [g.media for g in made].count("image") == 3
    assert [g.media for g in made].count("audio") == 2
    assert {g.episode_id for g in made} == {board.episode_id}
    assert total_usd(wanted) == sum(g.estimated_usd or 0 for g in made)
    assert await board.make() == []  # everything is there

    async with studio.db.session() as s:
        (await s.get_one(models.Episode, board.episode_id)).status = "blocking"
    film = await board.animatic()
    assert (film.kind, film.mime) == ("video", "video/mp4")
    assert abs((film.duration_ms or 0) - 11_500) <= 42  # one image
    assert (film.width, film.height) == (540, 960)
    path = tmp_path / "animatic.mp4"
    await studio.store.download(film.storage_key, path)
    assert board.deps.media is not None
    probed = await board.deps.media.probe(path)
    assert probed.audio_codec
    assert (await board.animatic()).id == film.id  # made once


async def test_another_key_image_recompiles_only_its_shot(board: Board) -> None:
    studio = board.studio
    await board.open(
        apart(studio, 1, "mira"), apart(studio, 2, "gus"), apart(studio, 3, "mira", "gus")
    )
    await board.make()
    before = await board.animatic()
    await board.status("generating")  # the animatic is approved: clips follow their key images
    units = await board.compile()
    assert len(units) == 3
    planned = await board.plan()
    keys = [c.still.key for c in planned.cards]

    # Another reference on the second shot: its image is of an older version, still shown.
    async with studio.db.session() as s:
        compiler = board.deps.compiler(s)
        second = (await compiler.compile(board.episode_id))[1]
        await compiler.set_overrides(
            second.row.id,
            [ReferenceOverride(op="remove", target_asset_id=studio.images["place"])],
        )
    changed = await board.plan()
    assert [c.fresh for c in changed.cards] == [True, False, True]
    assert [a == c.still.key for a, c in zip(keys, changed.cards, strict=True)] == [
        True,
        False,
        True,
    ]
    old = changed.cards[1].made
    [again] = await board.make(changed.cards[1].still.row.id)
    assert again.shot_id == changed.cards[1].still.row.id
    redone = await board.plan()
    assert all(c.fresh for c in redone.cards)
    assert old is not None
    assert redone.cards[1].made is not None
    assert redone.cards[1].made.asset.id != old.asset.id
    after = await board.compile()
    assert [after[k] == units[k] for k in units] == [True, False, True]
    assert (await board.animatic()).id != before.id

    # A person may prefer the older image, and come back.
    async with studio.db.session() as s:
        boards = board.deps.storyboards(s)
        shot = redone.cards[1].still.row.id
        await boards.choose(board.episode_id, shot, old.asset.id)
        preferred = (await boards.plan(board.episode_id)).cards[1].made
        assert preferred is not None
        assert (preferred.asset.id, preferred.chosen) == (old.asset.id, True)
        await boards.choose(board.episode_id, shot, None)
        with pytest.raises(NotFound):
            await boards.choose(board.episode_id, uuid.uuid4(), old.asset.id)
        sound = redone.cards[0].sounds[0].made
        assert sound is not None
        with pytest.raises(InvalidInput):
            await boards.choose(board.episode_id, shot, sound.asset.id)


async def test_a_clip_is_composed_on_the_key_images_once_the_animatic_is_approved(
    board: Board,
) -> None:
    studio = board.studio
    await board.open(studio.shot(1, "mira"), studio.shot(2, "gus"))
    await board.make()
    async with studio.db.session() as s:
        [unit] = await board.deps.compiler(s).compile(board.episode_id)
    assert not [r for r in unit.spec.references if r.item.role is RefRole.KEYFRAME]
    await board.status("generating")
    async with studio.db.session() as s:
        [unit] = await board.deps.compiler(s).compile(board.episode_id)
    sketches = [r.item for r in unit.spec.references if r.item.role is RefRole.KEYFRAME]
    assert [i.label for i in sketches] == ["storyboard of ep14.sh01", "storyboard of ep14.sh02"]
    images = [r.item.asset_id for r in unit.spec.references if r.item.media == "image"]
    for item in sketches:
        tag = f"@Image{images.index(item.asset_id) + 1}"
        assert f"Compose it as in {tag}" in unit.spec.prompt


async def test_a_line_said_again_is_not_paid_again(board: Board) -> None:
    studio = board.studio
    await board.open(studio.shot(1, "mira"), studio.shot(2, "mira"))
    await board.make()
    async with studio.db.session() as s:
        row = await s.get_one(models.Shot, (await board.plan()).cards[0].still.row.id)
        ir = ShotIR.model_validate(row.shot_ir)
        said = ir.dialogue[0].model_copy(update={"text": "Line 2."})
        row.shot_ir = ir.model_copy(update={"dialogue": [said]}).model_dump(mode="json")
    planned = await board.plan()
    assert planned.cards[0].sounds[0].made is not None  # the words of the other shot
    assert planned.heard
    assert await board.make() == []


@pytest.mark.parametrize(
    ("aspect", "size"), [("9:16", (540, 960)), ("16:9", (960, 540)), ("1:1", (540, 540))]
)
def test_frame_size(aspect: str, size: tuple[int, int]) -> None:
    assert frame_size(aspect, 540) == size
