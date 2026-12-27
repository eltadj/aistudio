"""The posts that wait for their hour or for their result, taken up again when the worker starts:
what a stopped Temporal, or a workflow that ended badly, left behind (D-06)."""

from __future__ import annotations

from temporalio.client import Client

from studio_core.config import load_workflows_config
from studio_core.db.session import Database
from studio_core.distribution.publications import waiting
from studio_core.errors import OrchestratorUnavailable
from studio_core.lab.launcher import TemporalLauncher
from studio_core.logging import get_logger
from studio_core.settings import Settings

log = get_logger("worker.calendar")


async def resume_publications(client: Client, settings: Settings, db: Database) -> int:
    """How many were woken. One already followed reads its row again, nothing more."""

    async def connected() -> Client:
        return client

    launcher = TemporalLauncher(
        connected,
        task_queue=settings.temporal_task_queue,
        config=load_workflows_config(settings.config_dir),
    )
    async with db.session() as s:
        ids = await waiting(s)
    try:
        for publication_id in ids:
            await launcher.wake_publication(publication_id)
    except OrchestratorUnavailable as exc:  # it does not keep the worker from working
        log.warning("worker.no_calendar", why=exc.detail)
        return 0
    log.info("worker.calendar_kept", waiting=len(ids))
    return len(ids)
