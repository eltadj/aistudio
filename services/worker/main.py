"""Temporal worker (docs/plan.md, sections 4 and 12).

    uv run python -m services.worker.main

Runs every long or paid task as idempotent activities, on the task queue TEMPORAL_TASK_QUEUE:
the workflows of the Lab (one generation, a sheet, an Autopilot run) and of an episode. Back ends
and Claude are built once per process, real ones with their key from the settings, fakes
everywhere but production.
"""

from __future__ import annotations

import asyncio
import signal

from temporalio.client import Client
from temporalio.worker import Worker

from services.worker.activities.autopilot import AutopilotActivities
from services.worker.activities.distribution import DistributionActivities
from services.worker.activities.lab import LabActivities
from services.worker.activities.learning import LearningActivities
from services.worker.activities.production import ProductionActivities
from services.worker.calendar import resume_publications
from services.worker.schedules import keep_nightly
from services.worker.workflows.character_sheet import CharacterSheetWorkflow
from services.worker.workflows.episode_build import EpisodeBuildWorkflow
from services.worker.workflows.generate_unit import GenerateUnitWorkflow
from services.worker.workflows.lab_autopilot import LabAutopilotWorkflow
from services.worker.workflows.lab_generation import LabGenerationWorkflow
from services.worker.workflows.model_trials import ModelTrialsWorkflow
from services.worker.workflows.nightly import NightlyWorkflow
from services.worker.workflows.publish import PublishWorkflow
from services.worker.workflows.wide_version import WideVersionWorkflow
from studio_core import __version__
from studio_core.agents.prompts import PromptLibrary
from studio_core.assets import ImageEmbedder, ObjectStore, S3ObjectStore
from studio_core.clients import (
    claude_client,
    modal_embedder,
    modal_tracker,
    open_publishers,
    transcriber,
)
from studio_core.config import (
    load_assets_config,
    load_budget_config,
    load_capsules_config,
    load_distribution_config,
    load_embedding_config,
    load_lab_presets,
    load_learning_config,
    load_lint_config,
    load_llm_config,
    load_production_config,
    load_qc_config,
    load_ui_config,
    load_voices_config,
    load_workflows_config,
)
from studio_core.crashes import watch_crashes
from studio_core.db.session import Database
from studio_core.deps import StudioDeps
from studio_core.distribution.publishers import Publishers
from studio_core.lab.backends import BackendPool
from studio_core.lab.launcher import connect_temporal
from studio_core.lab.runner import GenerationRunner, LabDeps
from studio_core.learning.canaries import load_canaries
from studio_core.logging import configure_logging, get_logger
from studio_core.media import MediaTools
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.llm import LLMClient
from studio_core.providers.registry import load_capabilities
from studio_core.settings import Settings, load_settings

log = get_logger("worker")


def studio_deps(
    settings: Settings,
    db: Database,
    store: ObjectStore,
    *,
    llm: LLMClient | None = None,
    embedder: ImageEmbedder | None = None,
    publishers: Publishers | None = None,
) -> StudioDeps:
    """`llm` and `embedder` replace the paid clients (fakes in tests and in the e2e server);
    `publishers` who sends to the networks (the same played ones as the API, in tests)."""
    config_dir = settings.config_dir
    assets_config = load_assets_config(config_dir)
    media = MediaTools(assets_config.media)
    presets = load_lab_presets(config_dir)
    llm_config = load_llm_config(config_dir)
    qc = load_qc_config(config_dir)
    capabilities = load_capabilities(config_dir)
    backends = BackendPool(
        capabilities,
        include_fakes=settings.studio_env != "prod",
        secret=lambda name: getattr(settings, name.lower(), None),
        media=media,
    )
    return StudioDeps(
        db=db,
        store=store,
        assets_config=assets_config,
        guard=BudgetGuard(db, load_budget_config(config_dir)),
        backends=backends,
        presign_ttl_s=settings.s3_presign_ttl_s,
        media=media,
        sheet_checks=presets.sheet_checks,
        in_set_sheets=presets.references.in_set_sheets,
        llm=llm or claude_client(settings, llm_config),
        llm_config=llm_config,
        agent_models=settings.agent_models,
        prompts=PromptLibrary(settings.prompts_dir),
        presets=presets,
        ui=load_ui_config(config_dir),
        capsules=load_capsules_config(config_dir, presets),
        production=load_production_config(config_dir),
        lint=load_lint_config(config_dir),
        voices=load_voices_config(config_dir, [m.voices for m in capabilities if m.voices]),
        qc=qc,
        learning=load_learning_config(config_dir),
        canaries=load_canaries(config_dir),
        transcriber=transcriber(settings, qc.speech, media),
        tracker=modal_tracker(settings, qc.tracker),
        publishers=publishers or open_publishers(settings, load_distribution_config(config_dir)),
        agent_max_turns=settings.agent_max_turns,
        embedder=embedder or modal_embedder(settings, load_embedding_config(config_dir)),
    )


def build_worker(client: Client, task_queue: str, deps: LabDeps) -> Worker:
    """Every workflow; the activities of those that need more than LabDeps, given StudioDeps."""
    activities = LabActivities(GenerationRunner(deps)).all()
    if isinstance(deps, StudioDeps):
        activities += AutopilotActivities(deps).all()
        activities += ProductionActivities(deps).all()
        activities += LearningActivities(deps).all()
        activities += DistributionActivities(deps).all()
    return Worker(
        client,
        task_queue=task_queue,
        workflows=[
            LabGenerationWorkflow,
            CharacterSheetWorkflow,
            LabAutopilotWorkflow,
            GenerateUnitWorkflow,
            EpisodeBuildWorkflow,
            NightlyWorkflow,
            ModelTrialsWorkflow,
            WideVersionWorkflow,
            PublishWorkflow,
        ],
        activities=activities,
    )


async def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level, json=settings.log_json, secrets=settings.secret_values())
    watch_crashes(settings, "worker")
    db = Database(settings.database_url, pool_size=settings.database_pool_size)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        client = await connect_temporal(settings)
        deps = studio_deps(settings, db, S3ObjectStore.from_settings(settings))
        async with build_worker(client, settings.temporal_task_queue, deps):
            learning = load_learning_config(settings.config_dir)
            await keep_nightly(
                client,
                settings.temporal_task_queue,
                cron=learning.nightly,
                zone=deps.guard.config.zone,
                config=load_workflows_config(settings.config_dir),
                trials_at_once=learning.router.at_once,
            )
            await resume_publications(client, settings, db)
            log.info("worker.started", task_queue=settings.temporal_task_queue, version=__version__)
            await stop.wait()
    finally:
        await db.dispose()
        log.info("worker.stopped")


if __name__ == "__main__":
    asyncio.run(main())
