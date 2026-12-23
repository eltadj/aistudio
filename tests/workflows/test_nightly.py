"""M9-05: the night of the studio on a real Temporal server: the appointment the worker keeps, and
the lessons it draws. Nothing here is paid: a night reads the database."""

from __future__ import annotations

import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from temporalio.client import Client
from temporalio.worker import Worker

from services.worker.activities.learning import LearningActivities
from services.worker.schedules import keep_nightly
from services.worker.workflows.nightly import NightlyWorkflow
from studio_core.config import load_workflows_config
from studio_core.lab.orchestration import NIGHTLY_WORKFLOW, NightlyInput
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import Desk
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration

CONFIG = load_workflows_config(Path(__file__).resolve().parents[2] / "config")
PARIS = ZoneInfo("Europe/Paris")


async def test_a_night_reads_the_decisions(desk: Desk, temporal_client: Client) -> None:
    queue = f"nightly-{uuid.uuid4().hex}"
    activities = LearningActivities(desk.deps)
    async with Worker(
        temporal_client,
        task_queue=queue,
        workflows=[NightlyWorkflow],
        activities=[activities.learn],
    ):
        await temporal_client.execute_workflow(
            NIGHTLY_WORKFLOW, NightlyInput.of(CONFIG), id=queue, task_queue=queue
        )


async def test_the_appointment_is_kept_up_to_date(temporal_client: Client) -> None:
    """Starting the worker again changes the hour, never makes a second appointment, and does not
    wake one that a person paused."""
    name = f"nightly-{uuid.uuid4().hex}"

    async def keep(cron: str) -> bool:
        return await keep_nightly(
            temporal_client, name, cron=cron, zone=PARIS, config=CONFIG, schedule_id=name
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
