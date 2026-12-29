"""M6-05 to M6-07: a clip is read, what is wrong is written, and a repair is another take.

The judge is a fake that says what each test asks; the clips, their cuts and their sounds are
real files of the fake back ends, put together again by FFmpeg.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from scripts.fake_showrunner import judge_clip
from services.worker.main import studio_deps
from studio_core.config import MediaConfig
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.lab.runner import GenerationRunner
from studio_core.media import MediaTools
from studio_core.perception.speech import FakeTranscriber, Heard, Word
from studio_core.production.repairs import RepairOption
from studio_core.providers.fake import FakeLLM
from tests.conductor import make_clip
from tests.conftest import make_settings
from tests.factories import grouping
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import Studio
from tests.integration.test_episode_compiler import studio as studio

pytestmark = pytest.mark.integration
MEDIA = MediaTools(MediaConfig())
Said = tuple[str, str, list[int]]
FAULTS = "free of visible faults"  # the question on artefacts, about the whole clip


class Mishears(FakeTranscriber):
    """Hears another line than the one of the script, `times` times."""

    times = 0

    async def words(self, sound: Path, request: dict[str, Any]) -> Heard:
        heard = await super().words(sound, request)
        if self.times <= 0:
            return heard
        self.times -= 1
        return Heard([Word("Potiron", w.start_s, w.end_s, w.speaker) for w in heard.words])


@dataclass
class Bench:
    """A clip, the fakes that make it, and what the judge says of it."""

    studio: Studio
    deps: StudioDeps
    llm: FakeLLM
    ears: Mishears
    wrong: Callable[[int, str], Said | None] = lambda depth, question: None
    unit_id: uuid.UUID = field(default_factory=uuid.uuid4)

    async def film(self, *shots: Any, mode: str = "copilot") -> models.Take:
        """The clip of these shots, filmed and read. Its first take. Several shots: a clip as
        they were before each shot had its own (ST-37)."""
        assert self.deps.production is not None
        self.deps.production = grouping(self.deps.production, len(shots))
        episode_id = await self.studio.episode(14, list(shots))
        async with self.studio.db.session() as s:
            episode = await s.get_one(models.Episode, episode_id)
            episode.mode, episode.status = mode, "generating"
            [unit] = await self.deps.compiler(s).compile(episode_id)
            self.unit_id = unit.row.id
            await self.deps.takes(s).open(unit, created_by="creator@example.com")
        await self.play()
        return (await self.takes())[0]

    async def play(self) -> None:
        await make_clip(self.deps, self.unit_id)

    async def takes(self) -> list[models.Take]:
        """First to last."""
        async with self.studio.db.session() as s:
            rows = await self.deps.takes(s).of_units([self.unit_id])
            return list(reversed(rows[self.unit_id]))

    async def options(self, take: models.Take) -> dict[str, RepairOption]:
        async with self.studio.db.session() as s:
            return {o.step.operator: o for o in await self.deps.repairs().options(s, take.id)}

    async def repair(self, take: models.Take, operator: str, said: str = "") -> models.Take:
        option = (await self.options(take))[operator]
        made = await self.deps.repairs().launch(take.id, option.step, by="creator", said=said)
        await self.play()
        last = (await self.takes())[-1]
        assert last.id == made
        return last

    async def defects(self, take: models.Take) -> list[models.Defect]:
        d = models.Defect
        async with self.studio.db.session() as s:
            return list(
                await s.scalars(select(d).where(d.take_id == take.id).order_by(d.t_start_ms))
            )

    async def checks(self, take: models.Take) -> list[models.QcCheck]:
        c = models.QcCheck
        async with self.studio.db.session() as s:
            return list(await s.scalars(select(c).where(c.take_id == take.id)))

    async def story(self, take: models.Take) -> tuple[models.Generation, models.Repair | None]:
        async with self.studio.db.session() as s:
            generation = await s.get_one(models.Generation, take.generation_id)
            repair = await s.scalar(
                select(models.Repair).where(models.Repair.output_take_id == take.id)
            )
            return generation, repair

    async def unit(self) -> models.GenerationUnit:
        async with self.studio.db.session() as s:
            return await s.get_one(models.GenerationUnit, self.unit_id)

    async def file(self, take: models.Take, tmp: Path) -> Path:
        async with self.studio.db.session() as s:
            clip = await self.deps.takes(s).clip(take)
        assert clip is not None
        path = tmp / f"{take.id}.mp4"
        await self.studio.store.download(clip.storage_key, path)
        return path


async def seconds(path: Path) -> float:
    return ((await MEDIA.probe(path)).duration_ms or 0) / 1000


async def colour(path: Path, at_s: float, tmp: Path) -> tuple[int, int, int]:
    image = await MEDIA.frame(path, tmp / f"{uuid.uuid4().hex}.png", at_s=at_s)
    raw = await MEDIA.raster(image, 9, 16)
    middle = 3 * (8 * 9 + 4)
    return raw[middle], raw[middle + 1], raw[middle + 2]


def near(a: tuple[int, int, int], b: tuple[int, int, int]) -> bool:
    return all(abs(x - y) <= 14 for x, y in zip(a, b, strict=True))


def far(a: tuple[int, int, int], b: tuple[int, int, int]) -> bool:
    """Clearly another image. The colours of the fakes are drawn at random: now and then two of
    them are so close that nobody could see a cut there (`cuts.min_score` in config/qc.yaml)."""
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / 3 > 30


@pytest.fixture
async def bench(studio: Studio, migrated_url: str) -> Bench:
    await studio.draw()
    llm = FakeLLM(usd_per_1k_tokens=0.001)
    deps = studio_deps(make_settings(migrated_url), studio.db, studio.store, llm=llm)
    deps.backends = studio.lab.app.state.backends
    assert deps.qc is not None
    verdict = deps.qc.verdict.model_copy(update={"audit": 0.0})  # a take in ten waits otherwise
    deps.qc = deps.qc.model_copy(update={"verdict": verdict})
    deps.transcriber = ears = Mishears(MEDIA)
    made = Bench(studio, deps, llm, ears)
    llm.on(
        purpose="production.judge_clip",
        respond=lambda call: judge_clip(call, lambda depth, text: made.wrong(depth, text)),
    )
    return made


# ---------------------------------------------------------------- the report (M6-05)
async def test_what_the_studio_finds_is_written(bench: Bench) -> None:
    def wrong(depth: int, question: str) -> Said | None:
        if question.startswith("Shot 2:") and "Gus" in question:  # not there, so nothing right
            return ("On ne voit pas Gus.", "Gus stands next to Mira.", [])
        return None

    bench.wrong = wrong
    take = await bench.film(bench.studio.shot(1, "mira"), bench.studio.shot(2, "mira", "gus"))
    assert take.status == "needs_review"
    assert take.take_confidence is not None and 0 < take.take_confidence < 0.4
    found = await bench.defects(take)
    assert [d.code for d in found] == ["MISSING_ENTITY"], [d.description for d in found]
    [gone] = found
    assert (gone.code, gone.severity, gone.status) == ("MISSING_ENTITY", "high", "open")
    assert gone.origin == "perception" and 0 <= gone.confidence <= 1
    assert (gone.t_start_ms, gone.t_end_ms) == (5000, 10000) and gone.shot_id is not None
    assert gone.description == "On ne voit pas Gus."
    assert gone.evidence["fix"] == "Gus stands next to Mira."
    checks = await bench.checks(take)
    kinds = {c.check_type for c in checks}
    assert kinds == {"shot", "duration", "dialogue", "action", "judge"}
    assert all(c.score is None or c.check_type == "duration" or 0 <= c.score <= 1 for c in checks)
    assert sum(c.check_type == "shot" for c in checks) == 2
    assert [c.passed for c in checks if c.check_type == "dialogue"] == [True, True]
    # Its price is in the ledger of the episode, next to the clip's.
    async with bench.studio.db.session() as s:
        c = models.CostLedgerEntry
        rows = list(await s.scalars(select(c).where(c.take_id == take.id)))
    assert "fake.transcriber" in {r.provider for r in rows}
    [call] = bench.llm.calls_for("production.judge_clip")
    assert call.metadata["take_id"] == str(take.id) and len(call.images) > 4
    # The same clip is never judged twice.
    async with bench.studio.db.session() as s:
        again = await s.get_one(models.Take, take.id)
        again.status = "stored"
    await bench.play()
    assert len(bench.llm.calls_for("production.judge_clip")) == 1
    assert len(await bench.defects(take)) == 1


async def test_without_claude_nothing_is_said_to_be_checked(bench: Bench) -> None:
    bench.llm.responders.clear()
    take = await bench.film(bench.studio.shot(1, "mira"), mode="autopilot")
    assert (take.status, take.take_confidence) == ("needs_review", None)
    [missing] = [c for c in await bench.checks(take) if c.check_type == "missing"]
    assert "Claude" in missing.details["why"]


async def test_a_line_said_otherwise_is_a_defect(bench: Bench) -> None:
    """Acceptance M6-04: the sound of the clip says something else than the script."""
    bench.ears.times = 1
    take = await bench.film(bench.studio.shot(1, "mira"))
    [line] = await bench.defects(take)
    assert (line.code, line.evidence["line_id"]) == ("DIALOGUE_MISMATCH", "l1")
    assert "Potiron" in line.description and line.confidence > 0.9


# ---------------------------------------------------------------- the operators (M6-06)
def on_first(part: str, *more: Any) -> Callable[[int, str], Said | None]:
    """Wrong on the first version only."""
    says: Said = ("Ce n’est pas ça.", "Mira has two hands.", list(more))
    return lambda depth, question: says if depth == 0 and part in question else None


async def test_an_edit_changes_the_clip_and_keeps_its_words(bench: Bench, tmp_path: Path) -> None:
    bench.wrong = on_first(FAULTS)
    first = await bench.film(bench.studio.shot(1, "mira"))
    options = await bench.options(first)
    assert set(options) == {"edit", "regenerate_unit"}  # a single shot is its clip
    assert all(o.usd > 0 for o in options.values())
    made = await bench.repair(first, "edit")
    generation, repair = await bench.story(made)
    assert (made.operator, made.parent_take_id, made.repair_depth) == ("edit", first.id, 1)
    assert made.status == "needs_review" and made.recipe is None
    assert generation.parent_generation_id == first.generation_id
    assert generation.spec["operator"] == "edit"
    assert generation.spec["prompt"].startswith("Mira has two hands. Change nothing else.")
    # The clip is read again: right this time, its line still there.
    assert await bench.defects(made) == []
    assert made.take_confidence == pytest.approx(0.96)
    [defect] = await bench.defects(first)
    assert repair is not None and repair.succeeded is True and defect.status == "fixed"
    assert (await bench.takes())[0].status == "needs_review"  # it can still be kept
    assert await seconds(await bench.file(made, tmp_path)) == pytest.approx(5, abs=0.1)


async def test_a_shot_is_filmed_again_in_its_place(bench: Bench, tmp_path: Path) -> None:
    def wrong(depth: int, question: str) -> Said | None:
        gone = depth == 0 and question.startswith("Shot 2:") and "on screen" in question
        return ("On ne voit personne.", "", []) if gone else None

    bench.wrong = wrong
    shots = [
        bench.studio.shot(1, "mira"),
        bench.studio.shot(2, "gus"),
        bench.studio.shot(3, "mira"),
    ]
    first = await bench.film(*shots)
    options = await bench.options(first)
    assert options["regenerate_shot"].recommended
    assert options["regenerate_shot"].usd < options["regenerate_unit"].usd
    made = await bench.repair(first, "regenerate_shot")
    generation, _ = await bench.story(made)
    assert made.recipe is not None and made.recipe["kind"] == "splice"
    assert (made.recipe["start_s"], made.recipe["end_s"]) == (5.0, 10.0)
    assert "Shot 2" not in generation.spec["prompt"]  # one shot, made alone
    before, after = await bench.file(first, tmp_path), await bench.file(made, tmp_path)
    a, b = await MEDIA.probe(before), await MEDIA.probe(after)
    assert (b.width, b.height, b.fps) == (a.width, a.height, a.fps)
    assert b.duration_ms == pytest.approx(a.duration_ms, abs=60)
    old = await colour(before, 7.5, tmp_path)
    assert near(await colour(after, 2.5, tmp_path), old)
    assert near(await colour(after, 12.5, tmp_path), old)
    new = await colour(after, 7.5, tmp_path)
    assert new != old and made.status == "needs_review"
    # The new shot opens on a real change of image: the checks see it.
    [cut] = [c for c in await bench.checks(made) if c.check_type == "shot" and c.t_start_ms == 5000]
    if far(new, old):
        assert cut.passed is True and await bench.defects(made) == []


async def test_the_end_is_filmed_again_from_a_good_beginning(bench: Bench, tmp_path: Path) -> None:
    bench.wrong = on_first("the creature of the reference", 17, 18)
    first = await bench.film(bench.studio.shot(1, "gus", duration_s=12.0))
    [drift] = await bench.defects(first)
    assert drift.code == "ID_DRIFT" and drift.t_start_ms > 7000
    options = await bench.options(first)
    assert options["trim_continue"].recommended
    made = await bench.repair(first, "trim_continue")
    generation, _ = await bench.story(made)
    assert generation.spec["operator"] == "continue"
    assert made.recipe is not None and made.recipe["kind"] == "join"
    before, after = await bench.file(first, tmp_path), await bench.file(made, tmp_path)
    assert await seconds(after) == pytest.approx(12, abs=0.1)
    old = await colour(before, 4, tmp_path)
    assert near(await colour(after, 4, tmp_path), old)
    assert not near(await colour(after, 11, tmp_path), old)


async def test_a_line_is_said_again_over_the_same_images(bench: Bench, tmp_path: Path) -> None:
    bench.ears.times = 1
    first = await bench.film(bench.studio.shot(1, "mira"))
    options = await bench.options(first)
    # A line costs next to nothing: what is paid is the check of the clip it makes.
    assert options["redub"].recommended and options["redub"].usd < Decimal("0.2")
    assert options["redub"].usd < options["regenerate_unit"].usd / 2
    made = await bench.repair(first, "redub")
    generation, repair = await bench.story(made)
    assert generation.media == "audio" and repair is not None and repair.succeeded is True
    before, after = await bench.file(first, tmp_path), await bench.file(made, tmp_path)
    assert near(await colour(after, 2, tmp_path), await colour(before, 2, tmp_path))
    assert await seconds(after) == pytest.approx(await seconds(before), abs=0.1)
    assert await MEDIA.pcm(after, sample_rate=8000) != await MEDIA.pcm(before, sample_rate=8000)


async def test_the_whole_clip_again_with_a_persons_words(bench: Bench) -> None:
    bench.wrong = on_first(FAULTS)
    first = await bench.film(bench.studio.shot(1, "mira"))
    made = await bench.repair(first, "regenerate_unit", said="Mira tient son parapluie")
    generation, _ = await bench.story(made)
    assert "Mira tient son parapluie" in generation.spec["prompt"]
    assert generation.instruction == "Mira tient son parapluie"
    assert made.recipe is None and made.cache_key == first.cache_key


async def test_somebody_pasted_on_their_set_is_filmed_again(bench: Bench) -> None:
    """ST-40: the studio says it, and offers to make the clip again from its validated image."""
    bench.wrong = lambda depth, question: (
        ("Mira semble collée sur le décor.", "Mira stands in the laundromat, in its light.", [1, 2])
        if depth == 0 and "cut out and pasted" in question
        else None
    )
    first = await bench.film(bench.studio.shot(1, "mira"))
    [pasted] = await bench.defects(first)
    assert (pasted.code, pasted.severity, pasted.shot_id is None) == (
        "COMPOSITE_LOOK", "high", False,
    )  # fmt: skip
    assert first.status == "needs_review" and (first.take_confidence or 0) < 0.4
    assert set(await bench.options(first)) == {"regenerate_unit"}
    made = await bench.repair(first, "regenerate_unit")
    generation, repair = await bench.story(made)
    assert "Mira stands in the laundromat, in its light." in generation.spec["prompt"]
    assert repair is not None and await bench.defects(made) == []


async def test_a_repair_that_fails_leaves_the_clip_as_it_was(bench: Bench) -> None:
    bench.wrong = on_first(FAULTS)
    first = await bench.film(bench.studio.shot(1, "mira"))
    option = (await bench.options(first))["edit"]
    made = await bench.deps.repairs().launch(first.id, option.step, by="creator")
    assert (await bench.takes())[0].status == "repairing"
    assert await bench.options(first) == {}  # one at a time
    generation, _ = await bench.story((await bench.takes())[1])
    await GenerationRunner(bench.deps).finish(generation.id, "cancelled", None)
    async with bench.studio.db.session() as s:
        await bench.deps.takes(s).step(bench.unit_id, cancel=True)
    before, after = await bench.takes()
    assert (before.status, after.id, after.status) == ("needs_review", made, "abandoned")
    assert (await bench.unit()).status == "needs_review"
    [defect] = await bench.defects(first)
    assert defect.status == "open" and "edit" in await bench.options(before)


async def test_a_kept_clip_stays_in_the_episode_until_its_repair_is_chosen(bench: Bench) -> None:
    bench.wrong = on_first(FAULTS)
    first = await bench.film(bench.studio.shot(1, "mira"))
    async with bench.studio.db.session() as s:
        await bench.deps.takes(s).choose(first.id, reviewer="creator")
    made = await bench.repair(first, "edit")
    before, after = await bench.takes()
    assert (before.status, after.status) == ("accepted", "needs_review")
    assert (await bench.unit()).status == "needs_review"
    async with bench.studio.db.session() as s:  # the person prefers the first one after all
        await bench.deps.takes(s).choose(first.id, reviewer="creator")
    before, after = await bench.takes()
    assert (before.status, after.id, after.status) == ("accepted", made.id, "superseded")
    assert (await bench.unit()).status == "approved"


# ---------------------------------------------------------------- the Autopilot (M6-07)
async def test_the_autopilot_repairs_then_keeps(bench: Bench) -> None:
    bench.wrong = on_first(FAULTS)
    await bench.film(bench.studio.shot(1, "mira"), mode="autopilot")
    before, after = await bench.takes()
    assert (after.parent_take_id, after.operator) == (before.id, "edit")
    assert (before.status, after.status) == ("superseded", "accepted")
    assert (await bench.unit()).status == "approved"
    async with bench.studio.db.session() as s:
        v = models.Review
        [word] = await s.scalars(select(v).where(v.item_id == after.id))
    assert (word.verdict, word.reviewer, word.was_audit) == ("accept", "agent:qc", False)


async def test_the_autopilot_stops_at_the_depth_and_asks_a_person(bench: Bench) -> None:
    """Acceptance M6-07: a repair that never works goes to a person, not on for ever."""
    bench.wrong = lambda depth, question: ("Trois mains.", "", []) if FAULTS in question else None
    await bench.film(bench.studio.shot(1, "mira"), mode="autopilot")
    takes = await bench.takes()
    assert bench.deps.production is not None
    assert [t.repair_depth for t in takes] == [0, 1, 2]
    assert takes[-1].repair_depth == bench.deps.production.takes.max_repair_depth
    assert {t.status for t in takes} == {"needs_review"}
    assert (await bench.unit()).status == "needs_review"
    _, repair = await bench.story(takes[1])
    assert repair is not None and repair.succeeded is False


async def test_the_autopilot_keeps_a_good_clip_but_shows_some_of_them(bench: Bench) -> None:
    good = await bench.film(bench.studio.shot(1, "mira"), mode="autopilot")
    assert good.status == "accepted"


async def test_one_good_clip_in_ten_waits_for_a_person(bench: Bench) -> None:
    assert bench.deps.qc is not None
    always = bench.deps.qc.verdict.model_copy(update={"audit": 1.0})
    bench.deps.qc = bench.deps.qc.model_copy(update={"verdict": always})
    take = await bench.film(bench.studio.shot(1, "mira"), mode="autopilot")
    assert take.status == "needs_review" and take.take_confidence == pytest.approx(0.96)
    async with bench.studio.db.session() as s:
        await bench.deps.takes(s).choose(take.id, reviewer="creator")
        v = models.Review
        [word] = await s.scalars(select(v).where(v.item_id == take.id))
    assert word.was_audit is True


async def test_the_autopilot_does_not_repair_past_the_budget(bench: Bench) -> None:
    bench.wrong = on_first(FAULTS)
    real = bench.deps.guard.estimate_usd

    async def nothing_left(usd: Any, **more: Any) -> Any:
        found = await real(usd, **more)
        return await real(Decimal(10_000), **more) if more.get("scope") == "episode" else found

    bench.deps.guard.estimate_usd = nothing_left  # type: ignore[method-assign]
    take = await bench.film(bench.studio.shot(1, "mira"), mode="autopilot")
    assert (take.status, len(await bench.takes())) == ("needs_review", 1)
