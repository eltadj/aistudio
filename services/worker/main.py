"""Temporal worker (docs/plan.md, sections 4 and 12).

    uv run python -m services.worker.main

Runs every long or paid task as idempotent activities: today LabGenerationWorkflow and
CharacterSheetWorkflow on the task queue TEMPORAL_TASK_QUEUE. Back ends are built once per
process, real ones with their key from the settings, fakes everywhere but production.
"""

from __future__ import annotations

import asyncio
import signal

from temporalio.client import Client
from temporalio.worker import Worker

from services.worker.activities.lab import LabActivities
from services.worker.workflows.character_sheet import CharacterSheetWorkflow
from services.worker.workflows.lab_generation import LabGenerationWorkflow
from studio_core import __version__
from studio_core.assets import ObjectStore, S3ObjectStore
from studio_core.config import load_assets_config, load_budget_config, load_lab_presets
from studio_core.db.session import Database
from studio_core.lab.backends import BackendPool
from studio_core.lab.launcher import connect_temporal
from studio_core.lab.runner import GenerationRunner, LabDeps
from studio_core.logging import configure_logging, get_logger
from studio_core.media import MediaTools
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.registry import load_capabilities
from studio_core.settings import Settings, load_settings

log = get_logger("worker")


def lab_deps(settings: Settings, db: Database, store: ObjectStore) -> LabDeps:
    assets_config = load_assets_config(settings.config_dir)
    media = MediaTools(assets_config.media)
    backends = BackendPool(
        load_capabilities(settings.config_dir),
        include_fakes=settings.studio_env != "prod",
        secret=lambda name: getattr(settings, name.lower(), None),
        media=media,
    )
    return LabDeps(
        db=db,
        store=store,
        assets_config=assets_config,
        guard=BudgetGuard(db, load_budget_config(settings.config_dir)),
        backends=backends,
        presign_ttl_s=settings.s3_presign_ttl_s,
        media=media,
        sheet_checks=load_lab_presets(settings.config_dir).sheet_checks,
    )


def build_worker(client: Client, task_queue: str, deps: LabDeps) -> Worker:
    activities = LabActivities(GenerationRunner(deps))
    return Worker(
        client,
        task_queue=task_queue,
        workflows=[LabGenerationWorkflow, CharacterSheetWorkflow],
        activities=activities.all(),
    )


async def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level, json=settings.log_json, secrets=settings.secret_values())
    db = Database(settings.database_url, pool_size=settings.database_pool_size)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        client = await connect_temporal(settings)
        deps = lab_deps(settings, db, S3ObjectStore.from_settings(settings))
        async with build_worker(client, settings.temporal_task_queue, deps):
            log.info("worker.started", task_queue=settings.temporal_task_queue, version=__version__)
            await stop.wait()
    finally:
        await db.dispose()
        log.info("worker.stopped")


if __name__ == "__main__":
    asyncio.run(main())
