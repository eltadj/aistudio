"""M9-07. Acceptance: a new video model added to the YAML is tried and rated without code, then
films the shots it does better."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from scripts.fake_showrunner import judge_clip
from studio_core.config import load_yaml
from studio_core.db import models
from studio_core.lab.backends import BackendPool
from studio_core.learning.canaries import UNIVERSE, ModelTrials
from studio_core.learning.router import CANARY, FIRST_PASS
from studio_core.providers.pricing import load_prices
from studio_core.providers.registry import CAPABILITIES_FILE, CapabilityRegistry
from tests.conductor import make_generation
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk
from tests.integration.test_episodes_api import desk as desk
from tests.integration.test_learning import History

pytestmark = pytest.mark.integration
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
FIRST, NEW, SECOND = "fake.video", "fake.newcomer", "fake.video-fine"
SHOTS = 6


def with_a_new_model(desk: Desk, usd_per_s: float = 0.0) -> None:
    """A few lines of capabilities.yaml, nothing else: until then, one model films."""
    written = copy.deepcopy(load_yaml(CAPABILITIES_FILE, CONFIG_DIR))
    entry = {**written["models"][FIRST], "label": "Nouveau venu", "cost_usd_per_s": usd_per_s}
    del written["models"][SECOND]
    written["models"][NEW] = entry
    pool = BackendPool(
        CapabilityRegistry.from_mapping(written, prices=load_prices(CONFIG_DIR)),
        include_fakes=True,
        media=desk.deps.media,
    )
    desk.deps.backends = desk.studio.lab.app.state.backends = pool


def blind_on(desk: Desk, *bad: tuple[str, str]) -> None:
    """Claude finds a fault in these (model, shot), and none elsewhere."""

    def judge(call: Any) -> dict[str, Any]:
        about = (call.metadata["backend_id"], call.metadata["trial"])
        seen = ("Il a trois mains", "Give him two hands", [1])
        return judge_clip(call, lambda depth, question: seen if about in bad else None)

    desk.llm.on(purpose="production.judge_clip", respond=judge)


async def film(desk: Desk, opened: list[Any]) -> None:
    for one in opened:
        await make_generation(desk.deps, one.generation_id)
        await desk.deps.trials().judge(one.trial_id)


async def evals(desk: Desk) -> dict[tuple[str, str, str], tuple[float, int]]:
    async with desk.studio.db.session() as s:
        rows = await s.scalars(select(models.ModelEval))
        return {(r.backend_id, r.shot_class, r.metric): (round(r.value, 2), r.n) for r in rows}


async def test_a_new_model_in_the_yaml_is_tried_then_films(desk: Desk) -> None:
    with_a_new_model(desk)
    all_shots = list(desk.deps.trials().canaries.set.clips)
    blind_on(desk, *((FIRST, shot) for shot in all_shots))
    trials: ModelTrials = desk.deps.trials()

    # Nobody allowed the night to spend: nothing starts by itself.
    assert await trials.night() == []
    before = await desk.ok("GET", "/model-trials")
    assert [(m["name"], m["first"], m["known"]) for m in before["models"]] == [
        (FIRST, True, 0),
        ("Nouveau venu", False, 0),
    ]
    assert {s["chosen"] for s in before["shots"]} == {FIRST} and before["night_usd"] is None

    after = await desk.ok("PUT", "/model-trials/night", usd=20)
    assert after["night_usd"] == 20
    opened = await trials.night()
    assert len(opened) == 2 * SHOTS  # both, on every shot
    running = await desk.ok("GET", "/model-trials")
    assert running["running"] == 2 * SHOTS
    await film(desk, opened)

    # The same words and references as a clip of an episode, in a universe no list shows.
    async with desk.studio.db.session() as s:
        made = await s.get_one(models.Generation, opened[0].generation_id)
        assert made.spec["planner_version"] == "canary" and made.spec["params"]["duration"] == 4
        home = await s.get_one(models.Universe, made.universe_id)
        assert home.slug == UNIVERSE and made.episode_id is None
    listed = await desk.ok("GET", "/universes")
    assert UNIVERSE not in {u["slug"] for u in listed["items"]}

    marks = await evals(desk)
    assert marks[NEW, "cu_single", CANARY] == (1.0, 1)
    assert marks[FIRST, "cu_single", CANARY] == (0.0, 1)
    assert len(marks) == 2 * SHOTS
    told = await desk.ok("GET", "/model-trials")
    assert told["running"] == 0
    smile = told["shots"][0]
    assert [(t["model"], t["right"]) for t in smile["last"]] == [
        (FIRST, False),
        ("Nouveau venu", True),
    ]
    assert "Il a trois mains" in smile["last"][0]["wrong"]
    assert all(t["clip"]["kind"] == "video" for t in smile["last"])

    # Six trial clips say too little: a second round is needed, and nothing is due before long.
    assert smile["chosen"] == FIRST
    assert await trials.night() == []
    much_later = datetime.now(UTC) + timedelta(days=trials.config.every_days + 1)
    await film(desk, await trials.night(much_later))
    told = await desk.ok("GET", "/model-trials")
    assert {s["chosen"] for s in told["shots"]} == {"Nouveau venu"}

    # It films the next episode; a clip already launched keeps the model it was launched with.
    studio = desk.studio
    shots = [studio.shot(n, "mira", duration_s=11.0) for n in range(1, 3)]
    episode = await studio.episode(14, shots)
    units = [c.row for c in await studio.compile(episode)]
    assert {u.backend_id for u in units} == {FIRST}  # that compiler was given no lessons
    async with studio.db.session() as s:
        u = models.GenerationUnit
        await s.execute(
            update(u).where(u.id == units[0].id).values(launched_key=units[0].cache_key)
        )
    async with studio.db.session() as s:
        filmed = [c.row.backend_id for c in await desk.deps.compiler(s).compile(episode)]
    assert filmed == [FIRST, NEW]
    desk.id = str(episode)
    clips = await desk.ok("GET", "/episodes/{id}/clips")
    assert clips["models"] == [FIRST, "Nouveau venu"]
    assert [c["model"] for c in clips["clips"]] == clips["models"]
    # Made again, the first one goes to the model that does better now.
    assert [c["next"]["model"] for c in clips["clips"]] == ["Nouveau venu"] * 2

    # What a person chooses comes before what the trials say (ST-51).
    await desk.ok("PUT", "/video-model", backend_id=FIRST)
    clips = await desk.ok("GET", "/episodes/{id}/clips")
    assert clips["models"] == [FIRST]
    await desk.ok("PUT", "/video-model", backend_id=None)
    assert (await desk.ok("GET", "/episodes/{id}/clips"))["models"] == [FIRST, "Nouveau venu"]


async def test_a_dearer_model_is_tried_but_never_chosen_by_itself(desk: Desk) -> None:
    with_a_new_model(desk, usd_per_s=0.5)
    blind_on(desk, *((FIRST, shot) for shot in desk.deps.trials().canaries.set.clips))
    trials = desk.deps.trials()
    for _ in range(trials.config.rounds):
        async with desk.studio.db.session() as s:
            opened = await trials.open(s, trials.round([FIRST, NEW]), by="creator@example.com")
        await film(desk, opened)
    told = await desk.ok("GET", "/model-trials")
    assert [m["dear"] for m in told["models"]] == [False, True]
    assert told["models"][1]["trials"] == {"right": 2 * SHOTS, "clips": 2 * SHOTS}
    assert {s["chosen"] for s in told["shots"]} == {FIRST}


async def test_a_person_launches_a_round_its_price_first(desk: Desk) -> None:
    with_a_new_model(desk, usd_per_s=0.1)
    price = await desk.ok("POST", "/model-trials/estimate", models=[NEW])
    assert price["clips"] == SHOTS
    assert price["estimated_usd"] > SHOTS * 4 * 0.1  # the films, then Claude's look at them
    assert price["requires_confirmation"]
    refused = await desk.call("POST", "/model-trials", models=[NEW])
    assert refused.status_code == 409
    told = await desk.ok("POST", "/model-trials", models=[NEW], confirm_usd=price["estimated_usd"])
    assert told["running"] == SHOTS
    launcher = desk.studio.lab.launcher
    assert [len(clips) for clips in launcher.trials] == [SHOTS]

    assert (await desk.call("POST", "/model-trials", models=["nobody"])).status_code == 422
    launcher.down = True
    confirm = price["estimated_usd"]
    down = await desk.call("POST", "/model-trials", models=[NEW], confirm_usd=confirm)
    assert down.status_code == 503
    told = await desk.ok("GET", "/model-trials")
    assert told["running"] == SHOTS  # those of the first launch only


async def test_only_a_person_decides_what_the_night_spends(desk: Desk) -> None:
    api = desk.api
    by_agent = await api.put("/model-trials/night", json={"usd": 5}, headers=AGENT)
    assert by_agent.status_code == 403
    launched = await api.post("/model-trials", json={"models": [FIRST]}, headers=AGENT)
    assert launched.status_code == 403
    assert (await desk.call("PUT", "/model-trials/night", usd=500)).status_code == 422
    await desk.ok("PUT", "/model-trials/night", usd=5)
    assert (await desk.ok("PUT", "/model-trials/night", usd=None))["night_usd"] is None


async def test_the_night_stays_within_its_budget(desk: Desk) -> None:
    with_a_new_model(desk)
    trials = desk.deps.trials()
    first, new = trials.films()
    allowed = trials.price(new) * 2 + trials.price(first) * 2
    await desk.ok("PUT", "/model-trials/night", usd=float(allowed))
    opened = await trials.night()
    assert len(opened) == 4
    async with desk.studio.db.session() as s:
        rows = list(await s.scalars(select(models.ModelTrial)))
        assert sorted(r.backend_id for r in rows) == [NEW, NEW, FIRST, FIRST]
    # The next night goes on with the others.
    assert len(await trials.night()) == 4


async def test_the_night_leaves_a_model_too_dear_to_a_person(desk: Desk) -> None:
    with_a_new_model(desk, usd_per_s=0.5)
    await desk.ok("PUT", "/model-trials/night", usd=20)
    assert len(await desk.deps.trials().night()) == SHOTS
    async with desk.studio.db.session() as s:
        rows = await s.scalars(select(models.ModelTrial))
        assert {r.backend_id for r in rows} == {FIRST}


async def test_a_clip_nobody_could_judge_says_nothing(desk: Desk) -> None:
    trials = desk.deps.trials()
    async with desk.studio.db.session() as s:
        opened = await trials.open(s, trials.round([FIRST])[:2], by="creator@example.com")
    lost, late = opened
    assert await trials.judge(lost.trial_id) == "failed"  # it was never filmed
    assert await trials.judge(lost.trial_id) == "failed"  # asked again: the same answer
    async with desk.studio.db.session() as s:
        t = models.ModelTrial
        old = datetime.now(UTC) - timedelta(days=2)
        await s.execute(update(t).where(t.id == late.trial_id).values(created_at=old))
    async with desk.studio.db.session() as s:
        await trials.score(s)
    told = await desk.ok("GET", "/model-trials")
    assert (told["running"], told["models"][0]["trials"]["clips"]) == (0, 0)
    assert await evals(desk) == {}


async def test_the_clips_of_episodes_speak_too(desk: Desk) -> None:
    history = History(desk)
    [unit, *_] = await history.units(1)
    await history.take(unit, 0.9, "accept")
    async with desk.studio.db.session() as s:
        s.add(
            models.ModelEval(
                backend_id="claude", shot_class="judge", metric="defect_recall", value=0.8, n=10
            )
        )
    async with desk.studio.db.session() as s:
        now = datetime(2026, 12, 2, tzinfo=UTC)
        await desk.deps.trials().score(s, now)
        await desk.deps.trials().score(s, now)  # the same answer, never twice
    marks = await evals(desk)
    assert marks == {
        (FIRST, "cu_single", FIRST_PASS): (1.0, 1),
        ("claude", "judge", "defect_recall"): (0.8, 10),
    }


async def test_another_model_behind_the_same_name_starts_again(desk: Desk) -> None:
    trials = desk.deps.trials()

    async def due(s: AsyncSession) -> list[str]:
        return [d.model.backend_id for d in await trials.due(s, datetime.now(UTC))]

    async with desk.studio.db.session() as s:
        opened = await trials.open(s, trials.round([FIRST]), by="creator@example.com")
    blind_on(desk)
    await film(desk, opened)
    async with desk.studio.db.session() as s:
        assert len(await trials.trials(s)) == SHOTS and FIRST not in await due(s)
        await s.execute(update(models.ModelTrial).values(model="the-one-before"))
    async with desk.studio.db.session() as s:
        assert await trials.trials(s) == []
        assert (await due(s)).count(FIRST) == SHOTS
