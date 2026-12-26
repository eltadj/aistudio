"""M5-03: EpisodeBuildWorkflow on a real Temporal server, with fake back ends and a FakeLLM.

The gates come in order; a cancel leaves nothing half paid; a restarted worker carries on; the
Autopilot passes the animatic alone when the canon check is silent, never the script.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from temporalio.client import Client

from scripts.fake_showrunner import check_board, check_film, write_continuity
from services.worker.main import build_worker, studio_deps
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import Forbidden, InvalidStateTransition
from studio_core.lab.backends import BackendPool
from studio_core.lab.launcher import TemporalLauncher
from studio_core.lab.orchestration import CANCEL_SIGNAL, episode_build_workflow_id
from studio_core.ledger.projections import Projector
from studio_core.ledger.store import MAIN
from studio_core.production.build import EpisodeBuild
from studio_core.production.episodes import EpisodeService
from studio_core.production.script import story_of
from studio_core.production.state import BuildState
from studio_core.providers.base import ProviderRequest
from studio_core.providers.fake import FakeImageBackend, FakeLLM, FakeVideoBackend
from tests.conftest import make_settings
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import Studio
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_scripts import LEARNS, RULE, answer, beat, line, script
from tests.workflows.test_lab_api_temporal import CAPS, FAST

pytestmark = pytest.mark.integration
CREATOR = "creator@example.com"


def two_scenes() -> dict[str, Any]:
    """One clip per scene: Gus rolls in, then Mira knows her sock."""
    first = script(beat("Gus roule vers le bac.", "gus"))
    second = script(
        beat("Mira reconnaît sa chaussette.", dialogue=[line("Ma chaussette !")], changes=LEARNS)
    )
    return {**first, "scenes": [*first["scenes"], *second["scenes"]]}


def drawn(number: int, second: str = "Mira lifts a red sock.") -> dict[str, Any]:
    def one(at: str, who: str, words: str, *lines: str) -> dict[str, Any]:
        return {
            "beat_id": at,
            "duration_s": 7.5,
            "framing": "medium",
            "yaw_deg": 0,
            "pitch_deg": 0,
            "lens_mm": 35,
            "move": "static",
            "placements": [
                {"entity": who, "mark": None, "facing": "camera", "action": "looks around"}
            ],
            "line_ids": list(lines),
            "description": words,
            "intent": "wonder",
            "continuous_with_previous": False,
        }

    at = f"ep{number}"
    return {
        "shots": [
            one(f"{at}.s1.b1", "gus", "Gus rolls to the tub."),
            one(f"{at}.s2.b1", "mira", second, f"{at}.s2.l1"),
        ]
    }


class HeldImages(FakeImageBackend):
    """Waits for `free` before it draws."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.free = asyncio.Event()
        self.free.set()
        self.asked = 0

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]:
        self.asked += 1
        await self.free.wait()
        return await super().run(req, dest_dir)


@dataclass
class Show:
    studio: Studio
    deps: StudioDeps
    client: Client
    queue: str
    llm: FakeLLM
    images: HeldImages
    launcher: TemporalLauncher
    episode_id: uuid.UUID = field(default_factory=uuid.uuid4)

    @asynccontextmanager
    async def service(self) -> AsyncIterator[EpisodeService]:
        """A decision of the person: written, then the episode is woken."""
        async with self.studio.db.session() as s:
            yield EpisodeService(s, self.deps)
        await self.launcher.wake_episode(self.episode_id)

    async def create(self, **more: Any) -> models.Episode:
        async with self.studio.db.session() as s:
            made = await EpisodeService(s, self.deps).create(
                self.studio.universe_id,
                intent="Gus retrouve la chaussette",
                target_seconds=15,
                **more,
            )
        self.episode_id = made.id
        return made

    async def settled(self) -> models.Episode:
        """The workflow has nothing left to do without a person."""
        handle = self.client.get_workflow_handle(episode_build_workflow_id(self.episode_id))
        await asyncio.wait_for(handle.result(), 60)
        return await self.episode()

    async def episode(self) -> models.Episode:
        async with self.studio.db.session() as s:
            return await s.get_one(models.Episode, self.episode_id)

    async def generations(self) -> list[models.Generation]:
        g = models.Generation
        async with self.studio.db.session() as s:
            return list(
                await s.scalars(
                    select(g).where(g.episode_id == self.episode_id).order_by(g.created_at, g.id)
                )
            )

    async def script(self) -> models.Episode:
        async with self.service() as episodes:
            await episodes.write_script(self.episode_id)
        return await self.settled()

    async def passes(self, gate: Any) -> models.Episode:
        async with self.service() as episodes:
            await episodes.approve(self.episode_id, gate, reviewer=CREATOR)
        return await self.settled()

    async def storyboard(self) -> None:
        async with self.service() as episodes:
            boards = self.deps.storyboards(episodes.session)
            wanted = await boards.wanted(await boards.plan(self.episode_id))
            await boards.launch(self.episode_id, wanted, by=CREATOR)

    async def film(self) -> None:
        async with self.service() as episodes:
            takes = self.deps.takes(episodes.session)
            await takes.launch(await takes.plan(self.episode_id), created_by=CREATOR)

    async def choose_all(self) -> models.Episode:
        async with self.service() as episodes:
            takes = self.deps.takes(episodes.session)
            units = await self.deps.compiler(episodes.session).units(self.episode_id)
            for found in (await takes.of_units([u.id for u in units])).values():
                await takes.choose(found[0].id, reviewer=CREATOR)
        return await self.settled()

    def says(self, purpose: str, respond: Any, contains: str = "") -> None:
        """Claude's answer from now on: before the ones it had."""
        self.llm.on(purpose=purpose, contains=contains, respond=respond)
        self.llm.responders.insert(0, self.llm.responders.pop())

    def worker(self) -> Any:
        return build_worker(self.client, self.queue, self.deps)


@pytest.fixture
def show(studio: Studio, temporal_client: Client, migrated_url: str) -> Show:
    llm = FakeLLM(usd_per_1k_tokens=0.01)
    llm.on(purpose="production.write_story", respond=lambda call: answer(script=two_scenes()))
    llm.on(purpose="production.lower_story", respond=lambda call: drawn(13))
    llm.on(purpose="production.write_continuity", respond=write_continuity)
    llm.on(purpose="production.check_board", respond=check_board)
    llm.on(purpose="production.check_film", respond=check_film)
    llm.on(
        purpose="lint.forbidden_action",
        respond=lambda call: {"violated": False, "evidence": "", "confidence": 0.9},
    )
    deps = studio_deps(make_settings(migrated_url), studio.db, studio.store, llm=llm)
    images = HeldImages(CAPS.get("fake.image"), cost_usd_per_image=0.04)
    video = FakeVideoBackend(CAPS.get("fake.video"), cost_usd_per_s=0.05)
    deps.backends = BackendPool(
        CAPS, include_fakes=True, adapters={"fake.image": images, "fake.video": video}
    )
    queue = f"test-episode-{uuid.uuid4().hex[:8]}"

    async def connect() -> Client:
        return temporal_client

    launcher = TemporalLauncher(connect, task_queue=queue, config=FAST)
    return Show(studio, deps, temporal_client, queue, llm, images, launcher)


async def test_an_episode_from_its_intent_to_the_canon(show: Show) -> None:
    """The three gates, in order, and what a person launches between them."""
    async with show.worker():
        made = await show.create()
        assert (made.number, made.branch, made.status) == (13, "ep-13", "draft")
        for gate in ("script", "animatic", "final"):  # nothing to say yes to yet
            with pytest.raises(InvalidStateTransition):
                await show.passes(gate)

        episode = await show.script()
        assert episode.status == "script_review"
        story = story_of(episode)
        assert story is not None and (story.target_seconds, story.aspect) == (15, "9:16")
        with pytest.raises(InvalidStateTransition):  # the animatic comes after the script
            await show.passes("animatic")

        episode = await show.passes("script")
        assert episode.status == "blocking"
        assert len(show.llm.calls_for("production.lower_story")) == 1
        assert await show.generations() == []  # nothing is drawn before a person launches it

        await show.storyboard()
        episode = await show.settled()
        assert episode.status == "animatic_review"
        done = await show.generations()
        assert sorted((g.media, g.status) for g in done) == [
            ("audio", "completed"),
            ("image", "completed"),
            ("image", "completed"),
        ]
        with pytest.raises(InvalidStateTransition):
            await show.passes("final")

        episode = await show.passes("animatic")
        assert episode.status == "generating"
        await show.film()
        episode = await show.settled()
        assert episode.status == "generating"  # two takes wait for the person
        clips = [g for g in await show.generations() if g.media == "video"]
        assert [g.status for g in clips] == ["completed", "completed"]
        assert all(g.request and g.request_hash for g in clips)

        assert (await show.choose_all()).status == "final_review"
        assert (await show.passes("final")).status == "published"

    episode = await show.episode()
    assert episode.published_at is not None
    assert episode.reserved_usd == 0
    async with show.studio.db.session() as s:
        main = await Projector(s).world(show.studio.universe_id, branch=MAIN)
        r = models.Review
        gates = [
            (row.note_anchor or {})["gate"]
            for row in await s.scalars(
                select(r).where(r.item_id == episode.id).order_by(r.created_at)
            )
        ]
    assert "sock-found" in main.facts
    assert gates == ["script", "animatic", "final"]


async def test_words_changed_after_the_shots_do_not_pay_the_cinematographer_again(
    show: Show,
) -> None:
    async with show.worker():
        await show.create()
        await show.script()
        before = await show.passes("script")
        story = story_of(before)
        assert story is not None
        data = story.model_dump(mode="json")
        data["scenes"][1]["beats"][0]["dialogue"][0]["text"] = "Ma chaussette, enfin !"
        async with show.service(), show.studio.db.session() as s:
            await show.deps.scripts().edit(
                s, show.episode_id, type(story).model_validate(data), author=CREATOR
            )
        assert (await show.settled()).status == "script_review"
        await show.passes("script")
        assert len(show.llm.calls_for("production.lower_story")) == 1
        async with show.studio.db.session() as s:
            shots = await show.deps.shot_lists().shots(s, show.episode_id)
        assert [i.text for shot in shots for i in shot.dialogue] == ["Ma chaussette, enfin !"]

        # A remark on the shot list does ask for another one.
        async with show.service() as episodes:
            await episodes.redraw(show.episode_id, "Mira plus près")
        assert (await show.settled()).status == "blocking"
        asked = show.llm.calls_for("production.lower_story")
        assert len(asked) == 2 and "They ask: Mira plus près" in asked[1].prompt


async def test_a_cancel_leaves_nothing_half_paid(show: Show) -> None:
    show.deps.production = show.deps.production.model_copy(  # type: ignore[union-attr]
        update={"build": show.deps.production.build.model_copy(update={"images": 1})}  # type: ignore[union-attr]
    )
    async with show.worker():
        await show.create()
        await show.script()
        await show.passes("script")
        show.images.free.clear()
        await show.storyboard()
        for _ in range(200):
            if show.images.asked:
                break
            await asyncio.sleep(0.05)
        assert show.images.asked == 1  # one at a time: the other waits
        workflow_id = episode_build_workflow_id(show.episode_id)
        await show.launcher.signal(workflow_id, CANCEL_SIGNAL)
        for _ in range(200):
            if any(g.status == "cancelled" for g in await show.generations()):
                break
            await asyncio.sleep(0.05)
        show.images.free.set()
        episode = await show.settled()
        assert episode.status == "blocking"  # it can be launched again
        images = [g for g in await show.generations() if g.media == "image"]
        # The one under way was asked for: it finishes, or its reservation was released.
        assert "cancelled" in [g.status for g in images]
        assert episode.reserved_usd == 0
        assert show.images.asked == 1

        await show.storyboard()
        assert (await show.settled()).status == "animatic_review"


async def test_a_restarted_worker_carries_on(show: Show) -> None:
    async with show.worker():
        await show.create()
        await show.script()
        await show.passes("script")
        show.images.free.clear()
        await show.storyboard()
        for _ in range(200):
            if show.images.asked == 2:
                break
            await asyncio.sleep(0.05)
    show.images.free.set()  # the first worker is gone, in the middle of two images
    async with show.worker():
        assert (await show.settled()).status == "animatic_review"
    done = [g for g in await show.generations() if g.media == "image"]
    assert [g.status for g in done] == ["completed", "completed"]
    assert (await show.episode()).reserved_usd == 0


async def test_the_autopilot_passes_the_animatic_alone_and_never_the_script(show: Show) -> None:
    async with show.worker():
        await show.create(mode="autopilot")
        assert (await show.script()).status == "script_review"  # it waits for a person
        async with show.studio.db.session() as s:
            with pytest.raises(Forbidden):
                await EpisodeService(s, show.deps).approve(
                    show.episode_id, "script", reviewer="agent:episode"
                )
        episode = await show.passes("script")
        # Drawn, watched by nobody, filmed: the takes wait for a person.
        assert episode.status == "generating"
        made = await show.generations()
        assert [g.status for g in made] == ["completed"] * 5
        assert {g.created_by for g in made} == {"agent:episode"}
        assert (await show.choose_all()).status == "final_review"  # and so does the end
        async with show.studio.db.session() as s:
            r = models.Review
            passed = await s.scalar(
                select(r).where(r.item_id == episode.id, r.reviewer == "agent:episode")
            )
        assert passed is not None and passed.note_anchor == {"gate": "animatic"}


async def test_a_warning_of_the_canon_keeps_the_animatic_for_a_person(show: Show) -> None:
    async with show.studio.db.session() as s:
        universe = await s.get_one(models.Universe, show.studio.universe_id)
        universe.config = {**universe.config, "rules": [{**RULE, "severity": "low"}]}
    show.says(
        "lint.forbidden_action",
        lambda call: {"violated": True, "evidence": "rolls up", "confidence": 0.95},
        contains="Gus rolls to the tub",
    )
    async with show.worker():
        await show.create(mode="autopilot")
        await show.script()
        episode = await show.passes("script")
    assert episode.status == "animatic_review"
    assert BuildState.read(episode).shot_notes
    assert not [g for g in await show.generations() if g.media == "video"]


async def test_the_autopilot_stops_before_the_budget_is_out(show: Show) -> None:
    async with show.worker():
        await show.create(mode="autopilot", budget_usd="0.50")
        await show.script()
        episode = await show.passes("script")
        assert episode.status == "generating"  # the images fit, the clips do not
        problem = BuildState.read(episode).problem
        assert problem is not None and (problem.step, problem.code) == ("clips", "budget_exceeded")
        async with show.service() as episodes:
            await episodes.set_budget(show.episode_id, 20)  # type: ignore[arg-type]
        await show.settled()
    assert [g.status for g in await show.generations() if g.media == "video"] == ["completed"] * 2


async def test_a_step_that_fails_is_said_and_can_be_asked_again(show: Show) -> None:
    show.says("production.write_story", lambda call: {"nothing": "valid"})
    async with show.worker():
        await show.create()
        episode = await show.script()
        assert episode.status == "draft"
        problem = BuildState.read(episode).problem
        assert problem is not None and problem.step == "script"
        show.says("production.write_story", lambda call: answer(script=two_scenes()))
        async with show.service() as episodes:
            await episodes.retry(show.episode_id)
        assert (await show.settled()).status == "script_review"


async def test_a_contradiction_is_answered_instead_of_a_script(show: Show) -> None:
    ways = [{"label": "La montrer", "intent": "a"}, {"label": "Changer le canon", "intent": "b"}]
    show.says(
        "production.write_story",
        lambda call: answer(
            conflict={"explanation": "Mira ne vole pas.", "options": ways}, reply="Non."
        ),
    )
    async with show.worker():
        await show.create()
        episode = await show.script()
    state = BuildState.read(episode)
    assert episode.status == "draft" and episode.story_ir is None
    assert state.conflict is not None and [o.label for o in state.conflict.options] == [
        "La montrer",
        "Changer le canon",
    ]


async def test_paused_nothing_starts(show: Show) -> None:
    async with show.worker():
        await show.create()
        await show.script()
        async with show.service() as episodes:
            await episodes.pause(show.episode_id, True)
        episode = await show.passes("script")
        assert episode.status == "blocking"
        assert show.llm.calls_for("production.lower_story") == []
        plan = await EpisodeBuild(show.deps).next(show.episode_id)
        assert (plan.paused, plan.jobs) == (True, [])
        async with show.service() as episodes:
            await episodes.pause(show.episode_id, False)
        await show.settled()
    assert len(show.llm.calls_for("production.lower_story")) == 1


async def test_an_abandoned_episode_never_reaches_the_canon(show: Show) -> None:
    async with show.worker():
        await show.create()
        await show.script()
        async with show.service() as episodes:
            await episodes.abandon(show.episode_id)
        assert (await show.settled()).status == "abandoned"
        with pytest.raises(InvalidStateTransition):
            await show.passes("script")
