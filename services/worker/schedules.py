"""The one appointment of the studio: its night (ADR 0019). The worker keeps it up to date when
it starts, from `config/learning.yaml`; a person may pause it in Temporal, and it stays paused."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from zoneinfo import ZoneInfo

from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleSpec,
    ScheduleUpdate,
    ScheduleUpdateInput,
)
from temporalio.service import RPCError

from studio_core.config import WorkflowsConfig
from studio_core.lab.orchestration import NIGHTLY_WORKFLOW, NightlyInput
from studio_core.logging import get_logger

NIGHTLY_SCHEDULE = "studio-nightly"
CATCH_UP = timedelta(hours=12)  # a night missed while the worker was away is done in the morning
log = get_logger("worker.schedules")


async def keep_nightly(
    client: Client,
    task_queue: str,
    *,
    cron: str,
    zone: ZoneInfo,
    config: WorkflowsConfig,
    trials_at_once: int,
    schedule_id: str = NIGHTLY_SCHEDULE,
) -> bool:
    """Create the schedule, or bring it up to date. A Temporal that refuses it does not keep the
    worker from working: False, and the reason is in the log."""
    wanted = Schedule(
        action=ScheduleActionStartWorkflow(
            NIGHTLY_WORKFLOW,
            NightlyInput.of(config, at_once=trials_at_once),
            id=schedule_id,
            task_queue=task_queue,
        ),
        spec=ScheduleSpec(cron_expressions=[cron], time_zone_name=zone.key),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP, catchup_window=CATCH_UP),
    )

    def update(found: ScheduleUpdateInput) -> ScheduleUpdate:
        return ScheduleUpdate(replace(wanted, state=found.description.schedule.state))

    try:
        try:
            await client.create_schedule(schedule_id, wanted)
        except ScheduleAlreadyRunningError:
            await client.get_schedule_handle(schedule_id).update(update)
    except RPCError as exc:
        log.warning("worker.no_schedule", schedule=schedule_id, why=exc.message)
        return False
    log.info("worker.schedule_kept", schedule=schedule_id, cron=cron, zone=zone.key)
    return True
