"""M9-05: the night of the studio on a real Temporal server: the appointment the worker keeps, and
the lessons it draws. Nothing here is paid: a night reads the database."""

from __future__ import annotations

import uuid
from decimal import Decimal
from itertools import product
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from temporalio.client import Client
from temporalio.worker import Worker

from scripts.fake_showrunner import judge_clip
from services.worker.activities.lab import LabActivities
from services.worker.activities.learning import LearningActivities
from services.worker.schedules import keep_nightly
from services.worker.workflows.lab_generation import LabGenerationWorkflow
from services.worker.workflows.model_trials import ModelTrialsWorkflow
from services.worker.workflows.nightly import NightlyWorkflow
from studio_core.config import load_workflows_config
from studio_core.db import models
from studio_core.lab.orchestration import NIGHTLY_WORKFLOW, NightlyInput
from studio_core.lab.runner import GenerationRunner
from studio_core.learning.router import CANARY
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import Desk
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration

CONFIG = load_workflows_config(Path(__file__).resolve().parents[2] / "config")
PARIS = ZoneInfo("Europe/Paris")


def judge_all_right(desk: Desk) -> None:
    desk.llm.on(purpose="production.judge_clip", respond=judge_clip)


async def test_a_night_reads_the_decisions(desk: Desk, temporal_client: Client) -> None:
    queue = f"nightly-{uuid.uuid4().hex}"
    activities = LearningActivities(desk.deps)
    async with Worker(
        temporal_client,
        task_queue=queue,
        workflows=[NightlyWorkflow],
        activities=activities.all(),
    ):
        await temporal_client.execute_workflow(
            NIGHTLY_WORKFLOW, NightlyInput.of(CONFIG, at_once=2), id=queue, task_queue=queue
        )


async def test_a_night_tries_the_models_a_person_allows(
    desk: Desk, temporal_client: Client
) -> None:
    """M9-07: each trial shot is filmed by each model, a few at once, judged, and the marks are
    written."""
    judge_all_right(desk)
    async with desk.deps.db.session() as s:
        await desk.deps.trials().set_night(s, Decimal(5), by="creator@example.com")
    queue = f"nightly-{uuid.uuid4().hex}"
    async with Worker(
        temporal_client,
        task_queue=queue,
        workflows=[NightlyWorkflow, ModelTrialsWorkflow, LabGenerationWorkflow],
        activities=[
            *LearningActivities(desk.deps).all(),
            *LabActivities(GenerationRunner(desk.deps)).all(),
        ],
    ):
        await temporal_client.execute_workflow(
            NIGHTLY_WORKFLOW, NightlyInput.of(CONFIG, at_once=2), id=queue, task_queue=queue
        )
    async with desk.deps.db.session() as s:
        trials = list(await s.scalars(select(models.ModelTrial)))
        marks = list(await s.scalars(select(models.ModelEval)))
    filming = [m.backend_id for m in desk.deps.backends.usable("video")]
    shots = desk.deps.trials().canaries.set.clips
    assert len(filming) == 2
    assert sorted((t.backend_id, t.canary) for t in trials) == sorted(product(filming, shots))
    assert {(t.status, t.is_right) for t in trials} == {("judged", True)}
    assert {(m.metric, m.value, m.n) for m in marks} == {(CANARY, 1.0, 1)}


async def test_the_appointment_is_kept_up_to_date(temporal_client: Client) -> None:
    """Starting the worker again changes the hour, never makes a second appointment, and does not
    wake one that a person paused."""
    name = f"nightly-{uuid.uuid4().hex}"

    async def keep(cron: str) -> bool:
        return await keep_nightly(
            temporal_client,
            name,
            cron=cron,
            zone=PARIS,
            config=CONFIG,
            trials_at_once=2,
            schedule_id=name,
        )

    handle = temporal_client.get_schedule_handle(name)
    try:
        assert await keep("17 3 * * *")
        first = (await handle.describe()).info.next_action_times[0].astimezone(PARIS)
        assert (first.hour, first.minute) == (3, 17)
        await handle.pause(note="holidays")
        assert await keep("40 4 * * *")
        found = await handle.describe()
        assert found.schedule.state.paused
        again = found.info.next_action_times[0].astimezone(PARIS)
        assert (again.hour, again.minute) == (4, 40)
    finally:
        await handle.delete()
