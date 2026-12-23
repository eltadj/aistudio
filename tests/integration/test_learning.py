"""M9-05: what the studio says of a clip is held against what a person did of it. Acceptance:
the calibration error is measured and shown; ten clips in a hundred are looked at all the same."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select

from services.worker.activities.learning import LearningActivities
from studio_core.compiler.references import PLANNER_VERSION
from studio_core.db import models
from studio_core.learning.outcomes import Outcomes
from studio_core.learning.service import confidence_curve
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk
from tests.integration.test_episodes_api import desk as desk
from tests.integration.test_repairs import Bench, Said
from tests.integration.test_repairs import bench as bench

pytestmark = pytest.mark.integration
SINCE = datetime(2026, 12, 1, tzinfo=UTC)


class History:
    """Clips of an episode, with what the studio said of each and what came of it."""

    def __init__(self, desk: Desk) -> None:
        self.desk = desk
        self.minutes = 0

    async def units(self, count: int) -> list[uuid.UUID]:
        studio = self.desk.studio
        shots = [studio.shot(n, "mira", duration_s=11.0) for n in range(1, 2 * count + 1)]
        episode = await studio.episode(14, shots)
        made = [c.row.id for c in await studio.compile(episode)]
        assert len(made) == count
        return made

    async def take(
        self,
        unit_id: uuid.UUID,
        said: float | None,
        *verdicts: str,
        status: str = "accepted",
        operator: str = "generate",
        by: str = "creator@example.com",
        audit: bool = False,
        planner: str | None = None,
    ) -> uuid.UUID:
        self.minutes += 1
        at = SINCE + timedelta(minutes=self.minutes)
        async with self.desk.studio.db.session() as s:
            unit = await s.get_one(models.GenerationUnit, unit_id)
            generation = models.Generation(
                universe_id=self.desk.studio.universe_id,
                episode_id=unit.episode_id,
                media="video",
                operator="generate",
                backend_id="fake.video",
                model="fake",
                spec={"planner_version": planner} if planner else {},
                status="completed",
                created_by="t@example.com",
            )
            s.add(generation)
            await s.flush()
            take = models.Take(
                unit_id=unit_id,
                generation_id=generation.id,
                operator=operator,
                status=status,
                raw_confidence=said,
                take_confidence=said,
                created_at=at,
            )
            s.add(take)
            await s.flush()
            for n, verdict in enumerate(verdicts):
                s.add(
                    models.Review(
                        item_type="take",
                        item_id=take.id,
                        verdict=verdict,
                        reviewer=by,
                        was_audit=audit,
                        created_at=at + timedelta(seconds=n + 1),
                    )
                )
            return take.id


@pytest.fixture
def history(desk: Desk) -> History:
    return History(desk)


async def read(desk: Desk) -> dict[str, Any]:
    found: dict[str, Any] = await desk.ok("GET", "/learning")
    return found


async def test_the_studio_learns_how_sure_it_is(desk: Desk, history: History) -> None:
    [unit, *_] = await history.units(1)
    empty = await read(desk)
    assert (empty["decisions"], empty["needed"], empty["calibration"]) == (0, 30, None)
    assert empty["audit_share"] == 0.1 and empty["accept_at"] == 0.85

    # It says 0.9 of clips a person keeps one time in two, and 0.3 of clips never kept.
    for n in range(20):
        await history.take(unit, 0.9, "accept" if n % 2 else "reject")
    for _ in range(8):
        await history.take(unit, 0.3, "reject")
    # Not decisions of a person on what the studio said: the studio's own, a clip never read.
    await history.take(unit, 0.9, "accept", by="agent:qc")
    await history.take(unit, None, "accept")
    after = await desk.ok("POST", "/learning/run")
    assert (after["decisions"], after["calibration"]) == (28, None)  # too few to learn from

    # The last word of a person counts, whatever they said before.
    await history.take(unit, 0.9, "accept", "reject")
    await history.take(unit, 0.9, "fix", "accept")
    waiting = await history.take(unit, 0.9, status="needs_review")
    decided = await history.take(unit, 0.9, "accept", audit=True)
    learned = await desk.ok("POST", "/learning/run")
    found = learned["calibration"]
    assert learned["decisions"] == found["decisions"] == 31
    assert found["active"] is True
    assert found["error_before"] == pytest.approx((23 * (0.9 - 12 / 23) + 8 * 0.3) / 31, abs=1e-4)
    assert found["error_after"] < 0.12 < found["error_before"]
    assert [(b["said"], round(b["kept"], 3), b["clips"]) for b in found["before"]] == [
        (0.3, 0.0, 8),
        (0.9, 0.522, 23),
    ]
    assert learned["audits"] == {"right": 1, "clips": 1}

    # A clip that waits says it the new way; one decided on keeps what it said that day.
    async with desk.studio.db.session() as s:
        said = {
            t.id: (t.raw_confidence, t.take_confidence)
            for t in await s.scalars(
                select(models.Take).where(models.Take.id.in_([waiting, decided]))
            )
        }
        curve = await confidence_curve(s)
    assert curve is not None
    assert said[waiting] == (pytest.approx(0.9), pytest.approx(curve(0.9)))
    assert 0.45 < curve(0.9) < 0.6
    assert said[decided] == (pytest.approx(0.9), pytest.approx(0.9))

    # The night does the same; with nothing new, nothing is written again.
    await LearningActivities(desk.deps).learn()
    async with desk.studio.db.session() as s:
        assert await s.scalar(select(func.count()).select_from(models.Calibration)) == 1
    assert (await read(desk))["calibration"] == found
    r = await desk.api.post("/learning/run", headers=AGENT)
    assert r.status_code == 403


async def test_right_the_first_time(desk: Desk, history: History) -> None:
    units = await history.units(5)
    await history.take(units[0], 0.9, "accept")
    await history.take(units[1], 0.9, "reject")  # refused, then another one kept
    await history.take(units[1], 0.9, "accept")
    await history.take(units[2], 0.4, status="superseded")  # repaired by the studio itself
    await history.take(units[2], 0.9, "accept", operator="regenerate_shot")
    await history.take(units[3], 0.9, "accept", by="agent:qc")  # kept in Autopilot
    await history.take(units[4], 0.9, status="needs_review")  # nobody said anything yet
    async with desk.studio.db.session() as s:
        found = await Outcomes(s).first_passes()
    assert {f.unit_id: f.kept for f in found} == dict(
        zip(units, [True, False, False, True], strict=False)
    )
    assert {(f.backend_id, f.shot_class) for f in found} == {("fake.video", "cu_single")}
    assert (await read(desk))["first_pass"] == {"right": 2, "clips": 4}


async def test_a_new_clip_is_said_as_sure_as_the_studio_was_right(bench: Bench) -> None:
    async with bench.studio.db.session() as s:
        s.add(
            models.Calibration(
                decisions=40,
                until=SINCE,
                points=[[0.0, 0.1], [1.0, 0.5]],
                error_before=0.3,
                error_after=0.05,
                bins={"before": [], "after": []},
                active=True,
            )
        )

    def wrong(depth: int, question: str) -> Said | None:
        return None

    bench.wrong = wrong
    take = await bench.film(bench.studio.shot(1, "mira"), mode="autopilot")
    assert take.raw_confidence is not None and take.raw_confidence > 0.85
    assert take.take_confidence == pytest.approx(0.1 + 0.4 * take.raw_confidence, abs=1e-3)
    assert take.status == "needs_review"  # sure of itself, but it was wrong one time in two


async def test_the_images_of_new_clips_try_what_was_right(desk: Desk, history: History) -> None:
    """M9-06: before enough decisions every clip follows the rules; then half of the new ones try
    another way, which each keeps for good."""
    assert desk.deps.learning is not None
    config = desk.deps.learning.references
    units = await history.units(config.needed + 4)

    async def versions() -> dict[uuid.UUID, str]:
        async with desk.studio.db.session() as s:
            found = await s.scalars(select(models.GenerationUnit))
            return {u.id: u.reference_package["planner_version"] for u in found}

    async def again() -> None:
        async with desk.studio.db.session() as s:
            row = await s.get_one(models.GenerationUnit, units[0])
            await desk.deps.compiler(s).compile(row.episode_id)

    assert set((await versions()).values()) == {PLANNER_VERSION}
    for n, unit in enumerate(units[: config.needed]):
        await history.take(unit, 0.9, "accept" if n % 2 else "reject", planner=PLANNER_VERSION)
    found = (await read(desk))["references"]
    assert found["stage"] == "trial" and found["rules"] == {"right": 10, "clips": 20}
    assert found["learned"] == {"right": 0, "clips": 0}
    assert [w["share"]["clips"] for w in found["ways"]] == [20, 0, 0, 0]
    assert found["ways"][0]["label"] is None

    await again()  # these clips had their way already
    assert set((await versions()).values()) == {PLANNER_VERSION}
    async with desk.studio.db.session() as s:  # as if they were new
        for unit in units:
            (await s.get_one(models.GenerationUnit, unit)).reference_package = {}
    await again()
    chosen = await versions()
    learned = {v for v in chosen.values() if v != PLANNER_VERSION}
    assert learned and all(v.startswith(f"learned-{config.version}:") for v in learned)
    assert PLANNER_VERSION in chosen.values()
    await again()
    assert await versions() == chosen
