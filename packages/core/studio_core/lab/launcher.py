"""Starting and cancelling LabGenerationWorkflow from the API (docs/plan.md, section 12).

The API starts a workflow by its name and never imports the worker. Tests replace the
launcher with one that records the calls, or point it at a test Temporal server.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import UUID

from temporalio.client import Client
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from studio_core.config import WorkflowsConfig
from studio_core.errors import OrchestratorUnavailable
from studio_core.lab.orchestration import (
    CANCEL_SIGNAL,
    CHARACTER_SHEET_WORKFLOW,
    LAB_GENERATION_WORKFLOW,
    CharacterSheetInput,
    LabGenerationInput,
    character_sheet_workflow_id,
    lab_generation_workflow_id,
)
from studio_core.logging import get_logger
from studio_core.settings import Settings

log = get_logger("lab.launcher")


class GenerationLauncher(Protocol):
    async def start(self, generation_id: UUID) -> None: ...

    async def cancel(self, generation_id: UUID) -> bool:
        """Signal `cancel`; False when no workflow runs for this generation."""
        ...

    async def start_sheet(self, sheet_id: UUID, generation_ids: list[UUID]) -> None: ...

    async def signal_sheet(self, sheet_id: UUID, signal: str) -> bool:
        """`pause`, `resume` or `cancel`; False when the sheet no longer runs."""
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
        client = await self._get_client()
        handle = client.get_workflow_handle(lab_generation_workflow_id(generation_id))
        try:
            await handle.signal(CANCEL_SIGNAL)
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                return False
            raise OrchestratorUnavailable(f"cannot cancel the generation: {exc.message}") from exc
        return True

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
        client = await self._get_client()
        handle = client.get_workflow_handle(character_sheet_workflow_id(sheet_id))
        try:
            await handle.signal(signal)
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                return False
            raise OrchestratorUnavailable(f"cannot {signal} the sheet: {exc.message}") from exc
        return True
