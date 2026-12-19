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
from temporalio.exceptions import ActivityError, ApplicationError, TimeoutError

with workflow.unsafe.imports_passed_through():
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
        NON_RETRYABLE_ERRORS,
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
        self, name: str, *args: Any, timeout_s: float, result_type: type | None = None
    ) -> Any:
        return await workflow.execute_activity(
            name,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=timeout_s),
            retry_policy=self.retry,
            result_type=result_type,
        )

    @workflow.run
    async def run(self, params: LabGenerationInput) -> str:
        r = params.retry
        self.retry = RetryPolicy(
            initial_interval=timedelta(seconds=r.initial_interval_s),
            backoff_coefficient=r.backoff,
            maximum_interval=timedelta(seconds=r.max_interval_s),
            maximum_attempts=r.max_attempts,
            non_retryable_error_types=list(NON_RETRYABLE_ERRORS),
        )
        gid = params.generation_id
        step = params.step_timeout_s
        try:
            self.phase = "preparing"
            plan: PreparedGeneration = await self._act(
                LAB_PREPARE, gid, timeout_s=step, result_type=PreparedGeneration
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
        cause = err.cause
        if isinstance(cause, ApplicationError):
            details = cause.details[0] if cause.details else None
            failure = GenerationFailure.of(details, cause.message)
            return ("budget_blocked" if cause.type == "BudgetExceeded" else "failed"), failure
        if isinstance(cause, TimeoutError):
            return "failed", GenerationFailure("timeout", str(cause), retryable=True)
        return "failed", GenerationFailure("internal_error", str(cause or err))

    async def _end(
        self, params: LabGenerationInput, status: str, failure: GenerationFailure | None
    ) -> str:
        self.phase = "finishing"
        await self._act(
            LAB_FINISH, params.generation_id, status, failure, timeout_s=params.step_timeout_s
        )
        self.phase = status
        return status
