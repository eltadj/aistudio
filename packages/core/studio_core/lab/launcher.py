"""Starting and cancelling LabGenerationWorkflow from the API (docs/plan.md, section 12).

The API starts a workflow by its name and never imports the worker. Tests replace the
launcher with one that records the calls, or point it at a test Temporal server.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol
from uuid import UUID

from temporalio.client import Client, WorkflowExecutionStatus, WorkflowQueryFailedError
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from studio_core.config import WorkflowsConfig
from studio_core.errors import OrchestratorUnavailable
from studio_core.lab.orchestration import (
    CANCEL_SIGNAL,
    CHARACTER_SHEET_WORKFLOW,
    EPISODE_BUILD_WORKFLOW,
    LAB_AUTOPILOT_WORKFLOW,
    LAB_GENERATION_WORKFLOW,
    MODEL_TRIALS_WORKFLOW,
    PUBLISH_WORKFLOW,
    STATUS_QUERY,
    WAKE_SIGNAL,
    WIDE_VERSION_WORKFLOW,
    CharacterSheetInput,
    EpisodeBuildInput,
    LabAutopilotInput,
    LabGenerationInput,
    ModelTrialsInput,
    PublishInput,
    TrialClip,
    WideVersionInput,
    character_sheet_workflow_id,
    episode_build_workflow_id,
    lab_autopilot_workflow_id,
    lab_generation_workflow_id,
    model_trials_workflow_id,
    publish_workflow_id,
    wide_version_workflow_id,
)
from studio_core.logging import get_logger
from studio_core.settings import Settings

log = get_logger("lab.launcher")
QUERY_TIMEOUT = timedelta(seconds=10)  # a worker answers a query at once, or not at all


@dataclass(frozen=True)
class WorkflowState:
    running: bool
    paused: bool = False


class GenerationLauncher(Protocol):
    async def start(self, generation_id: UUID) -> None: ...

    async def cancel(self, generation_id: UUID) -> bool:
        """Signal `cancel`; False when no workflow runs for this generation."""
        ...

    async def start_sheet(self, sheet_id: UUID, generation_ids: list[UUID]) -> None: ...

    async def signal_sheet(self, sheet_id: UUID, signal: str) -> bool:
        """`pause`, `resume` or `cancel`; False when the sheet no longer runs."""
        ...

    async def start_autopilot(self, run_id: UUID) -> None: ...

    async def start_trials(self, launch_id: UUID, clips: list[TrialClip], at_once: int) -> None:
        """The trial clips of the video models (M9-07)."""
        ...

    async def start_wide(self, episode_id: UUID) -> None:
        """The horizontal version of a published episode (D-02)."""
        ...

    async def wake_publication(self, publication_id: UUID) -> None:
        """A post for a network was confirmed or taken back: its workflow reads it again, and is
        started if there is none (D-06)."""
        ...

    async def wake_episode(self, episode_id: UUID) -> None:
        """Something changed in the database: the workflow of the episode reads it again, and is
        started if it had nothing left to do."""
        ...

    async def signal(self, workflow_id: str, signal: str, *args: Any) -> bool:
        """Any signal of any workflow; False when it no longer runs."""
        ...

    async def state(self, workflow_id: str) -> WorkflowState:
        """Whether a workflow runs, and whether it is paused."""
        ...


async def connect_temporal(settings: Settings) -> Client:
    api_key = settings.temporal_api_key.get_secret_value() if settings.temporal_api_key else None
    return await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
        api_key=api_key or None,
        tls=bool(api_key),
    )


class TemporalLauncher:
    def __init__(
        self,
        connect: Callable[[], Awaitable[Client]],
        *,
        task_queue: str,
        config: WorkflowsConfig,
    ) -> None:
        self._connect = connect
        self._client: Client | None = None
        self.task_queue = task_queue
        self.config = config

    async def _get_client(self) -> Client:
        if self._client is None:
            try:
                self._client = await self._connect()
            except Exception as exc:
                raise OrchestratorUnavailable(f"cannot reach Temporal: {exc}") from exc
        return self._client

    async def start(self, generation_id: UUID) -> None:
        client = await self._get_client()
        try:
            await client.start_workflow(
                LAB_GENERATION_WORKFLOW,
                LabGenerationInput.of(generation_id, self.config),
                id=lab_generation_workflow_id(generation_id),
                task_queue=self.task_queue,
            )
        except WorkflowAlreadyStartedError:
            log.info("lab.workflow_already_started", generation_id=str(generation_id))
            return
        except RPCError as exc:
            raise OrchestratorUnavailable(f"cannot start the generation: {exc.message}") from exc
        log.info("lab.workflow_started", generation_id=str(generation_id))

    async def cancel(self, generation_id: UUID) -> bool:
        return await self.signal(lab_generation_workflow_id(generation_id), CANCEL_SIGNAL)

    async def start_sheet(self, sheet_id: UUID, generation_ids: list[UUID]) -> None:
        client = await self._get_client()
        try:
            await client.start_workflow(
                CHARACTER_SHEET_WORKFLOW,
                CharacterSheetInput.of(sheet_id, generation_ids, self.config),
                id=character_sheet_workflow_id(sheet_id),
                task_queue=self.task_queue,
            )
        except WorkflowAlreadyStartedError:
            log.info("lab.sheet_already_started", sheet_id=str(sheet_id))
            return
        except RPCError as exc:
            raise OrchestratorUnavailable(f"cannot start the sheet: {exc.message}") from exc
        log.info("lab.sheet_started", sheet_id=str(sheet_id), sets=len(generation_ids))

    async def signal_sheet(self, sheet_id: UUID, signal: str) -> bool:
        return await self.signal(character_sheet_workflow_id(sheet_id), signal)

    async def start_autopilot(self, run_id: UUID) -> None:
        client = await self._get_client()
        try:
            await client.start_workflow(
                LAB_AUTOPILOT_WORKFLOW,
                LabAutopilotInput.of(run_id, self.config),
                id=lab_autopilot_workflow_id(run_id),
                task_queue=self.task_queue,
            )
        except WorkflowAlreadyStartedError:
            log.info("lab.autopilot_already_started", run_id=str(run_id))
            return
        except RPCError as exc:
            raise OrchestratorUnavailable(f"cannot start the Autopilot: {exc.message}") from exc
        log.info("lab.autopilot_started", run_id=str(run_id))

    async def start_trials(self, launch_id: UUID, clips: list[TrialClip], at_once: int) -> None:
        client = await self._get_client()
        try:
            await client.start_workflow(
                MODEL_TRIALS_WORKFLOW,
                ModelTrialsInput.of(clips, at_once, self.config),
                id=model_trials_workflow_id(launch_id),
                task_queue=self.task_queue,
            )
        except WorkflowAlreadyStartedError:
            log.info("models.trials_already_started", launch_id=str(launch_id))
            return
        except RPCError as exc:
            raise OrchestratorUnavailable(f"cannot start the trials: {exc.message}") from exc
        log.info("models.trials_started", launch_id=str(launch_id), clips=len(clips))

    async def start_wide(self, episode_id: UUID) -> None:
        client = await self._get_client()
        try:
            await client.start_workflow(
                WIDE_VERSION_WORKFLOW,
                WideVersionInput.of(episode_id, self.config),
                id=wide_version_workflow_id(episode_id),
                task_queue=self.task_queue,
            )
        except WorkflowAlreadyStartedError:
            log.info("distribution.wide_already_started", episode_id=str(episode_id))
            return
        except RPCError as exc:
            raise OrchestratorUnavailable(f"cannot start the 16:9 version: {exc.message}") from exc
        log.info("distribution.wide_started", episode_id=str(episode_id))

    async def wake_publication(self, publication_id: UUID) -> None:
        client = await self._get_client()
        try:
            await client.start_workflow(
                PUBLISH_WORKFLOW,
                PublishInput.of(publication_id, self.config),
                id=publish_workflow_id(publication_id),
                task_queue=self.task_queue,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                start_signal=WAKE_SIGNAL,
            )
        except RPCError as exc:
            raise OrchestratorUnavailable(f"cannot send the post: {exc.message}") from exc
        log.info("distribution.woken", publication_id=str(publication_id))

    async def wake_episode(self, episode_id: UUID) -> None:
        client = await self._get_client()
        try:
            await client.start_workflow(
                EPISODE_BUILD_WORKFLOW,
                EpisodeBuildInput.of(episode_id, self.config),
                id=episode_build_workflow_id(episode_id),
                task_queue=self.task_queue,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                start_signal=WAKE_SIGNAL,
            )
        except RPCError as exc:
            raise OrchestratorUnavailable(f"cannot wake the episode: {exc.message}") from exc
        log.info("episode.woken", episode_id=str(episode_id))

    async def signal(self, workflow_id: str, signal: str, *args: Any) -> bool:
        client = await self._get_client()
        handle = client.get_workflow_handle(workflow_id)
        try:
            await handle.signal(signal, args=list(args))
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                return False
            raise OrchestratorUnavailable(f"cannot {signal} {workflow_id}: {exc.message}") from exc
        return True

    async def state(self, workflow_id: str) -> WorkflowState:
        client = await self._get_client()
        handle = client.get_workflow_handle(workflow_id)
        try:
            described = await handle.describe()
            if described.status != WorkflowExecutionStatus.RUNNING:
                return WorkflowState(running=False)
            told = await handle.query(STATUS_QUERY, rpc_timeout=QUERY_TIMEOUT)
        except (RPCError, WorkflowQueryFailedError) as exc:
            if isinstance(exc, RPCError) and exc.status == RPCStatusCode.NOT_FOUND:
                return WorkflowState(running=False)
            raise OrchestratorUnavailable(f"cannot read {workflow_id}: {exc}") from exc
        return WorkflowState(running=True, paused=bool(told.get("paused", False)))
