"""Fixtures of the Lab API tests: the app with a recording launcher and fake back ends."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from services.api.main import create_app
from studio_core.assets import ObjectStore
from studio_core.db.session import Database
from studio_core.errors import OrchestratorUnavailable
from studio_core.lab.backends import BackendPool
from studio_core.lab.launcher import WorkflowState
from studio_core.lab.orchestration import TrialClip
from studio_core.providers.fake import FakeImageBackend, FakeVideoBackend
from studio_core.providers.registry import load_capabilities
from tests.conftest import make_settings, make_token

AUTH = {"Authorization": f"Bearer {make_token()}"}
CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)


@dataclass
class RecordingLauncher:
    """Records the launches; `running=False` answers a cancel as if no workflow existed."""

    running: bool = True
    down: bool = False
    started: list[uuid.UUID] = field(default_factory=list)
    cancelled: list[uuid.UUID] = field(default_factory=list)
    sheets: list[tuple[uuid.UUID, list[uuid.UUID]]] = field(default_factory=list)
    signals: list[tuple[uuid.UUID, str]] = field(default_factory=list)
    autopilots: list[uuid.UUID] = field(default_factory=list)
    trials: list[list[TrialClip]] = field(default_factory=list)
    episodes: list[uuid.UUID] = field(default_factory=list)  # woken
    sent: list[tuple[str, ...]] = field(default_factory=list)  # (workflow id, signal, args…)
    paused: bool = False
    wides: list[uuid.UUID] = field(default_factory=list)  # 16:9 versions asked for
    publications: list[uuid.UUID] = field(default_factory=list)  # posts to send or to look at

    async def start(self, generation_id: uuid.UUID) -> None:
        if self.down:
            raise OrchestratorUnavailable("cannot reach Temporal: connection refused")
        self.started.append(generation_id)

    async def cancel(self, generation_id: uuid.UUID) -> bool:
        self.cancelled.append(generation_id)
        return self.running

    async def start_sheet(self, sheet_id: uuid.UUID, generation_ids: list[uuid.UUID]) -> None:
        if self.down:
            raise OrchestratorUnavailable("cannot reach Temporal: connection refused")
        self.sheets.append((sheet_id, list(generation_ids)))

    async def signal_sheet(self, sheet_id: uuid.UUID, signal: str) -> bool:
        self.signals.append((sheet_id, signal))
        return self.running

    async def start_autopilot(self, run_id: uuid.UUID) -> None:
        if self.down:
            raise OrchestratorUnavailable("cannot reach Temporal: connection refused")
        self.autopilots.append(run_id)

    async def start_trials(
        self, launch_id: uuid.UUID, clips: list[TrialClip], at_once: int
    ) -> None:
        if self.down:
            raise OrchestratorUnavailable("cannot reach Temporal: connection refused")
        self.trials.append(clips)

    async def start_wide(self, episode_id: uuid.UUID) -> None:
        if self.down:
            raise OrchestratorUnavailable("cannot reach Temporal: connection refused")
        self.wides.append(episode_id)

    async def wake_publication(self, publication_id: uuid.UUID) -> None:
        if self.down:
            raise OrchestratorUnavailable("cannot reach Temporal: connection refused")
        self.publications.append(publication_id)

    async def wake_episode(self, episode_id: uuid.UUID) -> None:
        if self.down:
            raise OrchestratorUnavailable("cannot reach Temporal: connection refused")
        self.episodes.append(episode_id)

    async def signal(self, workflow_id: str, signal: str, *args: str) -> bool:
        self.sent.append((workflow_id, signal, *args))
        return self.running

    async def state(self, workflow_id: str) -> WorkflowState:
        return WorkflowState(running=self.running, paused=self.paused)


@dataclass
class Lab:
    api: httpx.AsyncClient
    app: FastAPI
    launcher: RecordingLauncher
    image: FakeImageBackend
    video: FakeVideoBackend

    def pool(self) -> BackendPool:
        pool: BackendPool = self.app.state.backends
        return pool


@pytest.fixture
async def lab(db: Database, migrated_url: str, object_store: ObjectStore) -> AsyncIterator[Lab]:
    launcher = RecordingLauncher()
    app = create_app(
        settings=make_settings(migrated_url), db=db, store=object_store, launcher=launcher
    )
    image = FakeImageBackend(CAPS.get("fake.image"), cost_usd_per_image=0.4)
    video = FakeVideoBackend(CAPS.get("fake.video"), cost_usd_per_s=0.05)
    app.state.backends = BackendPool(
        CAPS, include_fakes=True, adapters={"fake.image": image, "fake.video": video}
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
    ) as client:
        yield Lab(client, app, launcher, image, video)
