"""LabGenerationWorkflow: one generation of the Creative Lab (docs/plan.md, section 12).

    prepare (request + hash written, cost reserved) → cancel? → submit, poll…, collect
                                                            or run (image, audio)
                                                    → settle
    any failure → finish (failed, budget_blocked) · cancel before submission → finish

Deterministic code only (hard rule 5): every read, write and call is an activity, called by
name. The `cancel` signal only sets a flag, read before anything is submitted; a job already
submitted is paid for and finishes. Retry policy and timeouts come in the input (read from
config/workflows.yaml when the API starts the workflow).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import activity_failure, heard_within, retry_policy
    from studio_core.lab.orchestration import (
        CANCEL_SIGNAL,
        LAB_COLLECT,
        LAB_FINISH,
        LAB_GENERATION_WORKFLOW,
        LAB_POLL,
        LAB_PREPARE,
        LAB_RUN,
        LAB_SETTLE,
        LAB_SUBMIT,
        GenerationFailure,
        LabGenerationInput,
        PreparedGeneration,
    )


@workflow.defn(name=LAB_GENERATION_WORKFLOW)
class LabGenerationWorkflow:
    def __init__(self) -> None:
        self.cancel_requested = False
        self.phase = "queued"
        self.retry = RetryPolicy()

    @workflow.signal(name=CANCEL_SIGNAL)
    def cancel(self) -> None:
        self.cancel_requested = True

    @workflow.query
    def status(self) -> dict[str, Any]:
        return {"phase": self.phase, "cancel_requested": self.cancel_requested}

    async def _act(
        self,
        name: str,
        *args: Any,
        timeout_s: float,
        result_type: type | None = None,
        heartbeat_s: float = 0,
    ) -> Any:
        return await workflow.execute_activity(
            name,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=timeout_s),
            heartbeat_timeout=heard_within(heartbeat_s),
            retry_policy=self.retry,
            result_type=result_type,
        )

    @workflow.run
    async def run(self, params: LabGenerationInput) -> str:
        self.retry = retry_policy(params.retry)
        gid = params.generation_id
        step = params.step_timeout_s
        try:
            self.phase = "preparing"
            plan: PreparedGeneration = await self._act(
                LAB_PREPARE,
                gid,
                timeout_s=params.collect_timeout_s if params.heartbeat_s else step,
                result_type=PreparedGeneration,
                heartbeat_s=params.heartbeat_s,
            )
            if self.cancel_requested:
                return await self._end(params, "cancelled", None)
            if plan.asynchronous:
                self.phase = "submitting"
                await self._act(LAB_SUBMIT, gid, timeout_s=params.submit_timeout_s)
                self.phase = "waiting"
                deadline = workflow.now() + timedelta(seconds=plan.timeout_s)
                while not await self._act(LAB_POLL, gid, timeout_s=step, result_type=bool):
                    if workflow.now() >= deadline:
                        failure = GenerationFailure(
                            "timeout", f"no result after {plan.timeout_s:g} s", retryable=True
                        )
                        return await self._end(params, "failed", failure)
                    await workflow.sleep(timedelta(seconds=plan.poll_interval_s))
                self.phase = "collecting"
                await self._act(
                    LAB_COLLECT, gid, timeout_s=params.collect_timeout_s, result_type=int
                )
            else:
                self.phase = "running"
                await self._act(
                    LAB_RUN,
                    gid,
                    timeout_s=plan.timeout_s + params.collect_timeout_s,
                    result_type=int,
                )
            self.phase = "settling"
            await self._act(LAB_SETTLE, gid, timeout_s=step)
        except ActivityError as err:
            status, failure = self._failure(err)
            return await self._end(params, status, failure)
        self.phase = "completed"
        return "completed"

    @staticmethod
    def _failure(err: ActivityError) -> tuple[str, GenerationFailure]:
        kind, failure = activity_failure(err)
        return ("budget_blocked" if kind == "BudgetExceeded" else "failed"), failure

    async def _end(
        self, params: LabGenerationInput, status: str, failure: GenerationFailure | None
    ) -> str:
        self.phase = "finishing"
        await self._act(
            LAB_FINISH, params.generation_id, status, failure, timeout_s=params.step_timeout_s
        )
        self.phase = status
        return status
