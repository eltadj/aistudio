"""M5-07: the key image of each shot, the temporary voices, the animatic. Acceptance: an MP4 is
produced with the fakes; another key image recompiles only its shot."""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from services.worker.main import studio_deps
from studio_core.compiler.references import PLANNER_VERSION
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.continuity import ContinuitySheet, Hands, Look, RoomPlan, ShotSheet
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import ReferenceOverride
from studio_core.ir.shot import ShotIR
from studio_core.lab.runner import GenerationRunner
from studio_core.production.compile import CompiledUnit
from studio_core.production.state import BuildState
from studio_core.production.storyboard import Storyboard, frame_size, total_usd
from studio_core.settings import Settings
from tests.conftest import make_settings
from tests.factories import grouping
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

    async def compiled(self) -> list[CompiledUnit]:
        async with self.studio.db.session() as s:
            return list(await self.deps.compiler(s).compile(self.episode_id))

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


def pictures(unit: CompiledUnit) -> list[ReferenceItem]:
    return [r.item for r in unit.spec.references if r.item.media == "image"]


async def test_the_shots_open_on_their_key_images_once_the_animatic_is_approved(
    board: Board,
) -> None:
    """ST-37 and ST-43: what a person validated is what the clip opens on, and the only image it
    is sent, whether somebody speaks or not. The clip of a shot is its own."""
    studio = board.studio
    await board.open(studio.shot(1, "mira"), studio.shot(2, "gus", dialogue=[]))
    await board.make()
    before = await board.compiled()
    assert [u.unit.shot_ids for u in before] == [["ep14.sh01"], ["ep14.sh02"]]
    assert not [i for u in before for i in pictures(u) if i.role is RefRole.KEYFRAME]
    await board.status("generating")
    spoken, silent = await board.compiled()
    for unit, key in ((spoken, "ep14.sh01"), (silent, "ep14.sh02")):
        assert [i.label for i in pictures(unit)] == [f"storyboard of {key}"]
        assert "Open exactly on @Image1: this very picture" in unit.spec.prompt
        assert "stay as in this first picture until the last image" in unit.spec.prompt
    # Mira has no voice of her own yet: her line of the storyboard is what is sent.
    [voice] = spoken.spec.references[1:]
    planned = await board.plan()
    heard = planned.cards[0].sounds[0].made
    assert heard is not None and (voice.item.role, voice.item.asset_id) == (
        RefRole.VOICE,
        heard.asset.id,
    )
    assert [p.code for p in spoken.plan.problems] == ["storyboard_voice"]
    assert "The lips of whoever speaks follow every word." in spoken.spec.prompt
    assert len(silent.spec.references) == 1

    # A repair that films the end of the clip again: drawn like its key image, never opened on it.
    async with studio.db.session() as s:
        _, _, tail = await board.deps.compiler(s).alone(
            spoken.row.id, ["ep14.sh01"], 4.0, by=spoken.by, tail=True
        )
    assert tail.references == spoken.spec.references
    assert "@Image1 is how this shot is drawn" in tail.prompt
    assert "Open exactly on" not in tail.prompt
    assert "stay as in this picture until the last image" in tail.prompt


async def test_a_line_written_since_is_said_by_the_same_voice(board: Board) -> None:
    """Its words are not in the storyboard yet: another line of the same person gives the voice."""
    studio = board.studio
    await board.open(studio.shot(1, "mira"), studio.shot(2, "mira"), studio.shot(3, "gus"))
    await board.make()
    await board.status("generating")
    planned = await board.plan()
    async with studio.db.session() as s:
        row = await s.get_one(models.Shot, planned.cards[0].still.row.id)
        ir = ShotIR.model_validate(row.shot_ir)
        said = ir.dialogue[0].model_copy(update={"text": "Something nobody has heard yet."})
        row.shot_ir = ir.model_copy(update={"dialogue": [said]}).model_dump(mode="json")
    [first, second, _] = await board.compiled()
    other = planned.cards[1].sounds[0].made
    assert other is not None
    assert [u.spec.references[-1].item.asset_id for u in (first, second)] == [other.asset.id] * 2


async def test_a_reference_changed_for_the_storyboard_is_in_the_drawing_already(
    board: Board,
) -> None:
    """Sent beside its key image, on its plain background, it would have the shot put together
    again. Changed since the drawing, it goes: that is what the person asks for."""
    studio = board.studio
    await board.open(studio.shot(1, "mira", dialogue=[]))
    front, left = studio.images["front"], studio.images["left"]

    async def change(*overrides: ReferenceOverride) -> CompiledUnit:
        async with studio.db.session() as s:
            compiler = board.deps.compiler(s)
            [unit] = await compiler.compile(board.episode_id)
            return await compiler.set_overrides(unit.row.id, overrides)

    [unit] = await board.compiled()
    assert front in {i.asset_id for i in pictures(unit)}
    item = next(i for i in pictures(unit) if i.asset_id == left)
    swapped = ReferenceOverride(op="replace", target_asset_id=front, item=item)
    await change(swapped)
    [made] = await board.make()
    drawn = {r["item"]["asset_id"] for r in made.spec["references"]}
    assert str(left) in drawn and str(front) not in drawn
    await board.status("generating")
    [unit] = await board.compiled()
    assert [i.role for i in pictures(unit)] == [RefRole.KEYFRAME]
    async with studio.db.session() as s:
        sha256 = (await s.get_one(models.Asset, front)).sha256
    added = item.model_copy(update={"asset_id": front, "sha256": sha256})
    since = await change(swapped, ReferenceOverride(op="add", item=added))
    assert [i.asset_id for i in pictures(since)][1:] == [front]


async def test_the_shots_filmed_together_stay_together(board: Board) -> None:
    """Before ST-37 a clip held several shots. One already launched keeps them; one that nobody
    launched is cut into a clip per shot."""
    studio = board.studio
    shots = [studio.shot(n, "mira", duration_s=3) for n in (1, 2, 3, 4)]
    board.deps.production = grouping(board.deps.production, 2)
    await board.open(*shots)
    async with studio.db.session() as s:
        first, _ = await board.deps.compiler(s).units(board.episode_id)
        first.launched_key = "launched before"
    board.deps.production = grouping(board.deps.production, 1)
    assert [u.unit.shot_ids for u in await board.compiled()] == [
        ["ep14.sh01", "ep14.sh02"],
        ["ep14.sh03"],
        ["ep14.sh04"],
    ]


async def test_a_clip_already_filmed_keeps_its_request_until_it_is_filmed_again(
    board: Board,
) -> None:
    """The clips made before ST-37 took only the framing of their key image. Nothing makes a kept
    one « à refaire »; asked again, it opens on its image."""
    studio = board.studio
    await board.open(studio.shot(1, "mira"))
    await board.make()
    await board.status("generating")
    async with studio.db.session() as s:
        [row] = await board.deps.compiler(s).units(board.episode_id)
        row.reference_package = row.reference_package | {"planner_version": "rules-1"}
        row.launched_key = "launched before"
    [old] = await board.compiled()
    assert old.row.reference_package["planner_version"] == "rules-1"
    assert pictures(old)[-1].role is RefRole.KEYFRAME and len(pictures(old)) > 1
    assert "What everybody looks like comes from their own references." in old.spec.prompt
    assert not [r for r in old.spec.references if r.item.media == "audio"]  # as it was sent
    [same] = await board.compiled()
    assert same.row.cache_key == old.row.cache_key
    async with studio.db.session() as s:
        compiler = board.deps.compiler(s)
        [unit] = await compiler.compile(board.episode_id)
        # What the screen says of its next take, and a repair by filming it all again.
        repaired = (await compiler.renewed([unit]))[0].spec
        assert [r.item.role for r in repaired.references] == [RefRole.KEYFRAME, RefRole.VOICE]
        assert unit.row.cache_key == old.row.cache_key
    async with studio.db.session() as s:
        takes = board.deps.takes(s)
        asked = await takes.plan(board.episode_id, [old.row.id])
        await takes.launch(asked, created_by="creator@example.com")
    [new] = await board.compiled()
    assert [r.item.role for r in new.spec.references] == [RefRole.KEYFRAME, RefRole.VOICE]
    assert new.row.launched_key == new.row.cache_key != old.row.cache_key


async def test_a_clip_filmed_before_it_was_told_its_length_keeps_its_request(board: Board) -> None:
    """TM-05: a shot of 2 s is filmed in a clip of 4. The clips launched when only the length of
    the shot was said are not to be made again for that; made again, they are told."""
    studio = board.studio
    await board.open(studio.shot(1, "mira", duration_s=2))
    await board.make()
    await board.status("generating")
    async with studio.db.session() as s:
        [row] = await board.deps.compiler(s).units(board.episode_id)
        row.reference_package = row.reference_package | {"planner_version": "rules-2"}
        row.launched_key = "launched before"
    [old] = await board.compiled()
    assert old.spec.prompt.startswith("Shot 1, 0-2s: ") and "is over by" not in old.spec.prompt
    async with studio.db.session() as s:
        compiler = board.deps.compiler(s)
        [unit] = await compiler.compile(board.episode_id)
        [again] = await compiler.renewed([unit])
        assert unit.row.cache_key == old.row.cache_key
    assert again.spec.prompt.startswith("Shot 1, 0-4s: ")
    assert "All of this is over by 2s" in again.spec.prompt
    assert again.spec.references == old.spec.references and again.unit.duration_s == 4
    # Nobody has launched it yet: it is asked the way clips are asked for now.
    async with studio.db.session() as s:
        [row] = await board.deps.compiler(s).units(board.episode_id)
        row.launched_key = ""
    [new] = await board.compiled()
    assert new.spec.prompt == again.spec.prompt
    assert new.row.reference_package["planner_version"] == PLANNER_VERSION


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


# ---------------------------------------------------------------- one after the other (ST-45)
def sheet_of(studio: Studio, shots: list[ShotIR], **looks: list[str]) -> ContinuitySheet:
    """Everybody in the same clothes from beginning to end; `looks` says otherwise, by shot."""
    who = {p.entity.slug: p.entity for s in shots for p in s.placements}
    every = [*who, *(i for ids in looks.values() for i in ids if i not in who)]
    return ContinuitySheet(
        looks=[
            Look(
                look_id=i,
                entity=who[i.split("-")[0]],
                name=i,
                pictured="-" not in i,
                clothes=f"the clothes of {i}",
                shoes="black boots",
            )
            for i in every
        ],
        rooms=[RoomPlan(place=shots[0].location, layout="the machines on the left")],
        shots=[
            ShotSheet(
                shot_id=s.shot_id,
                looks=looks.get(s.shot_id[-4:], [p.entity.slug for p in s.placements]),
                hands=[Hands(entity=s.placements[0].entity, opens="a red sock", ends="empty")],
                light="neon light from above",
                behind="the machines, on the left",
                action="opens the drum, then lets the sock fall",
            )
            for s in shots
        ],
    )


async def keep(board: Board, sheet: ContinuitySheet | None) -> None:
    async with board.studio.db.session() as s:
        row = await s.get_one(models.Episode, board.episode_id)
        state = BuildState.read(row)
        state.continuity.sheet = sheet
        state.write(row)


async def ask(board: Board, *shots: uuid.UUID) -> tuple[list[models.Generation], Decimal]:
    """The images of these shots, asked and not made yet; and what was announced."""
    async with board.studio.db.session() as s:
        boards = board.deps.storyboards(s)
        wanted = await boards.wanted(await boards.plan(board.episode_id), list(shots) or None)
        drawn = [w for w in wanted if w.kind == "storyboard"]
        return await boards.launch(board.episode_id, drawn, by="me@example.com"), total_usd(drawn)


async def turn(board: Board, waiting: list[models.Generation]) -> list[models.Generation]:
    async with board.studio.db.session() as s:
        rows = [await s.get_one(models.Generation, g.id) for g in waiting]
        rows = [g for g in rows if g.status == "queued"]
        return await board.deps.storyboards(s).in_turn(board.episode_id, rows)


async def draw(board: Board, *rows: models.Generation) -> None:
    runner = GenerationRunner(board.deps)
    for row in rows:
        await runner.prepare(row.id)
        await runner.run(row.id)
        await runner.settle(row.id)


async def test_each_image_is_drawn_after_the_ones_it_must_agree_with(board: Board) -> None:
    studio = board.studio
    shots = [
        studio.shot(1, "mira", dialogue=[]),
        studio.shot(2, "gus", dialogue=[]),
        studio.shot(3, "mira", dialogue=[]),
        studio.shot(4, "mira", "gus", dialogue=[]),
    ]
    await board.open(*shots)
    plain = [c.still.key for c in (await board.plan()).cards]
    await keep(board, sheet_of(studio, shots, sh03=["mira-nightgown"]))
    cards = (await board.plan()).cards
    assert not {c.still.key for c in cards} & set(plain)  # another request: the sheet is in it
    said = cards[0].still.spec.prompt
    assert "Mira wears the clothes of mira; shoes: black boots." in said
    assert "The room never changes: the machines on the left." in said
    assert "Mira's hands: a red sock." in said and "very first instant" in said
    assert "give the face, the hair colour and the build only" not in said
    assert "give the face, the hair colour and the build only" in cards[2].still.spec.prompt

    waiting, announced = await ask(board)
    order = {g.shot_id: n for n, g in enumerate(waiting)}
    seen: list[list[int]] = []
    while ready := await turn(board, waiting):
        seen.append([order[g.shot_id] for g in ready])
        await draw(board, *ready)
    # All in one room: each remembers the ones before. The fourth has nothing to learn from the
    # third, where Mira is in other clothes: they are drawn together.
    assert seen == [[0], [1], [2, 3]]

    made = {c.shot.shot_id: c.made for c in (await board.plan()).cards}
    async with studio.db.session() as s:
        rows = [await s.get_one(models.Generation, g.id) for g in waiting]
        after = [(g.sheet or {})["after"] for g in rows]
        # The fourth: who is in it was drawn in the second and the first; the third is another look.
        assert after == [
            [],
            ["ep14.sh01"],
            ["ep14.sh02", "ep14.sh01"],
            ["ep14.sh02", "ep14.sh01"],
        ]
        last = rows[3].spec
        frames = [r for r in last["references"] if r["item"]["role"] == "continuity"]
        first = made["ep14.sh01"]
        assert first is not None
        assert frames[1]["item"]["asset_id"] == str(first.asset.id)
        assert "Gus looks the same here" in last["prompt"]
        assert "Mira looks the same here" in last["prompt"]
        spent = sum((g.estimated_usd or Decimal(0) for g in rows), Decimal(0))
        assert announced >= spent  # the frames it is drawn after were in the price
    assert all(c.fresh for c in (await board.plan()).cards)  # they do not change its key


async def test_an_image_made_again_waits_only_for_what_is_being_drawn(board: Board) -> None:
    studio = board.studio
    shots = [studio.shot(n, "mira", dialogue=[], description=f"Moment {n}.") for n in (1, 2, 3)]
    await board.open(*shots)
    await keep(board, sheet_of(studio, shots))
    waiting, _ = await ask(board)
    while ready := await turn(board, waiting):
        await draw(board, *ready)
    first, second, third = [c.still.row.id for c in (await board.plan()).cards]

    # The second and the third again: the third waits, and takes the new second image.
    waiting, _ = await ask(board, second, third)
    [ready] = await turn(board, waiting)
    assert ready.shot_id == second
    await draw(board, ready)
    [ready] = await turn(board, waiting)
    assert ready.shot_id == third
    new = (await board.plan()).cards[1].made
    assert new is not None
    assert str(new.asset.id) in {r["item"]["asset_id"] for r in ready.spec["references"]}

    # The first again: nothing before it, so it agrees with the ones after it.
    waiting, _ = await ask(board, first)
    [ready] = await turn(board, waiting)
    assert (ready.sheet or {})["after"] == ["ep14.sh02", "ep14.sh03"]


async def test_without_a_sheet_everything_is_drawn_at_once(board: Board) -> None:
    studio = board.studio
    await board.open(*(studio.shot(n, "mira", dialogue=[]) for n in (1, 2, 3)))
    waiting, announced = await ask(board)
    assert len(await turn(board, waiting)) == 3
    assert announced == sum(g.estimated_usd or 0 for g in waiting)
    assert all("after" not in (g.sheet or {}) for g in waiting)


async def test_the_clip_is_told_how_its_gesture_goes(board: Board) -> None:
    studio = board.studio
    shots = [studio.shot(1, "mira", dialogue=[])]
    await board.open(*shots)
    await board.make()
    await board.status("generating")
    [before] = await board.compiled()
    await keep(board, sheet_of(studio, shots))
    [clip] = await board.compiled()
    said = clip.spec.prompt
    assert "in this order, each one finished before the next: opens the drum, then lets" in said
    assert "When the shot ends, Mira's hands: empty." in said
    assert (
        "Nothing appears, disappears, doubles" in said
        and "Nothing appears" not in before.spec.prompt
    )
