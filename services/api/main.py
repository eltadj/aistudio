"""FastAPI application (docs/plan.md, section 16).

    uv run uvicorn services.api.main:app --reload

Settings are loaded at start-up: a missing variable stops the process with an explicit
ConfigError. Every route lives under /api/v1 and errors are RFC 9457 problem details.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from services.api.problems import PROBLEM_RESPONSES, install_problem_handlers
from services.api.routers import (
    assets,
    assist,
    autopilot,
    budget,
    capabilities,
    capsules,
    change_sets,
    chat,
    costs,
    dev,
    distribution,
    drafts,
    entities,
    episodes,
    explorations,
    film_edit,
    gallery,
    generations,
    health,
    image_model,
    learning,
    mentions,
    publications,
    references,
    review,
    sheets,
    stages,
    stream,
    takes,
    trials,
    units,
    universes,
    video_model,
    voices,
    workflows,
)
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
from studio_core.costs import FalPlatform
from studio_core.crashes import watch_crashes
from studio_core.db.session import Database
from studio_core.distribution.publishers import Publishers
from studio_core.lab.backends import BackendPool
from studio_core.lab.launcher import GenerationLauncher, TemporalLauncher, connect_temporal
from studio_core.learning.canaries import load_canaries
from studio_core.logging import configure_logging, get_logger
from studio_core.media import MediaTools
from studio_core.providers.llm import LLMClient
from studio_core.providers.registry import load_capabilities
from studio_core.settings import Settings, load_settings

API_PREFIX = "/api/v1"


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    llm: LLMClient | None = None,
    store: ObjectStore | None = None,
    launcher: GenerationLauncher | None = None,
    assist_llm: LLMClient | None = None,
    embedder: ImageEmbedder | None = None,
    fal_platform: FalPlatform | None = None,
    publishers: Publishers | None = None,
) -> FastAPI:
    """`launcher` replaces the Temporal launcher (tests record the launches or point at a
    test server); `assist_llm` the Claude client of the assist actions (FakeLLM in tests);
    `embedder` the identity embedder of capsule builds (a fake one in tests); `fal_platform`
    the client of fal's prices and billing (a mock transport in tests); `publishers` who sends to
    the networks (the played ones, shared with the worker, in tests)."""

    def configure(app: FastAPI, s: Settings) -> None:
        app.state.settings = s
        app.state.lint_config = load_lint_config(s.config_dir)
        app.state.assets_config = load_assets_config(s.config_dir)
        app.state.capabilities = load_capabilities(s.config_dir)
        app.state.capabilities.check_secrets(Settings.secret_names())
        app.state.budget_config = load_budget_config(s.config_dir)
        app.state.ui_config = load_ui_config(s.config_dir)
        app.state.workflows_config = load_workflows_config(s.config_dir)
        app.state.lab_presets = load_lab_presets(s.config_dir)
        app.state.production_config = load_production_config(s.config_dir)
        app.state.capsules_config = load_capsules_config(s.config_dir, app.state.lab_presets)
        app.state.voices_config = load_voices_config(
            s.config_dir, [m.voices for m in app.state.capabilities if m.voices]
        )
        app.state.embedding_config = load_embedding_config(s.config_dir)
        app.state.embedder = (
            embedder if embedder is not None else modal_embedder(s, app.state.embedding_config)
        )
        app.state.llm_config = load_llm_config(s.config_dir)
        app.state.prompts = PromptLibrary(s.prompts_dir)
        app.state.assist_llm = (
            assist_llm if assist_llm is not None else claude_client(s, app.state.llm_config)
        )
        app.state.backends = BackendPool(
            app.state.capabilities,
            include_fakes=s.studio_env != "prod",
            secret=lambda name: getattr(s, name.lower(), None),
            media=MediaTools(app.state.assets_config.media),
        )
        app.state.publishers = publishers or open_publishers(
            s, load_distribution_config(s.config_dir)
        )
        app.state.qc_config = load_qc_config(s.config_dir)
        app.state.learning_config = load_learning_config(s.config_dir)
        app.state.canaries = load_canaries(s.config_dir)
        app.state.tracker = modal_tracker(s, app.state.qc_config.tracker)
        app.state.transcriber = transcriber(
            s, app.state.qc_config.speech, MediaTools(app.state.assets_config.media)
        )
        app.state.launcher = launcher or TemporalLauncher(
            lambda: connect_temporal(s),
            task_queue=s.temporal_task_queue,
            config=app.state.workflows_config,
        )
        app.state.store = store or S3ObjectStore.from_settings(s)
        app.state.fal_platform = fal_platform

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        s = settings or load_settings()
        configure_logging(s.log_level, json=s.log_json, secrets=s.secret_values())
        watch_crashes(s, "api")
        if settings is None:
            configure(app, s)
        app.state.llm = llm
        app.state.db = db or Database(s.database_url, pool_size=s.database_pool_size)
        get_logger("api").info("api.started", env=s.studio_env, version=__version__)
        try:
            yield
        finally:
            for task in list(app.state.background_tasks):
                task.cancel()
            hub = getattr(app.state, "realtime", None)
            if hub is not None:
                await hub.stop()
            if db is None:
                await app.state.db.dispose()

    app = FastAPI(
        title="AI Animation Studio API",
        version=__version__,
        lifespan=lifespan,
        responses=PROBLEM_RESPONSES,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
    )
    if settings is not None:
        configure(app, settings)
    elif store is not None:
        app.state.store = store
    app.state.llm = llm
    app.state.background_tasks = set()
    app.state.realtime = None
    cors_origins = (
        settings.cors_origins
        if settings is not None
        else [o for o in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",") if o]
    )
    if db is not None:
        app.state.db = db
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )
    install_problem_handlers(app)

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(health.router)
    api.include_router(universes.router)
    api.include_router(entities.router)
    api.include_router(drafts.router)
    api.include_router(explorations.router)
    api.include_router(generations.router)
    api.include_router(gallery.router)
    api.include_router(sheets.router)
    api.include_router(voices.router)
    api.include_router(autopilot.router)
    api.include_router(workflows.router)
    api.include_router(change_sets.router)
    api.include_router(assets.router)
    api.include_router(capsules.router)
    api.include_router(budget.router)
    api.include_router(costs.router)
    api.include_router(capabilities.router)
    api.include_router(image_model.router)
    api.include_router(video_model.router)
    api.include_router(mentions.router)
    api.include_router(references.router)
    api.include_router(units.router)
    api.include_router(takes.router)
    api.include_router(episodes.router)
    api.include_router(film_edit.router)
    api.include_router(stages.router)
    api.include_router(review.router)
    api.include_router(distribution.router)
    api.include_router(distribution.webhooks)
    api.include_router(publications.router)
    api.include_router(learning.router)
    api.include_router(trials.router)
    api.include_router(assist.router)
    api.include_router(chat.router)
    api.include_router(stream.router)
    api.include_router(dev.router)
    app.include_router(api)
    return app


app = create_app()
