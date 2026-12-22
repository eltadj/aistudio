"""LabAutopilotWorkflow: a guided journey conducted inside its envelope (docs/plan.md, sections
12, 17.7 and 17.10; L2-09, ADR 0012).

    loop: wait while paused → cancelled, or a person took over? finish
          → autopilot_decide (what happened last, the instruction given meanwhile)
               think    → autopilot_think (Claude writes the profile, ranks the concepts)
               generate → LabGenerationWorkflow child (id lab-generation-<id>)
               end      → stopped, or done

A stop ends the workflow: the run waits in the database, and « Continuer » starts another one
under the same id. Signals only change this state: `pause` lets the generation under way finish
and starts no other; `amend` goes to the next decision, or to the generation decided but not yet
started. Deterministic code only (hard rule 5).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError
from temporalio.workflow import ChildWorkflowHandle

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import activity_failure, retry_policy
    from studio_core.lab.orchestration import (
        AMEND_SIGNAL,
        AUTOPILOT_DECIDE,
        AUTOPILOT_FINISH,
        AUTOPILOT_THINK,
        CANCEL_SIGNAL,
        LAB_AMEND,
        LAB_AUTOPILOT_WORKFLOW,
        LAB_FINISH,
        LAB_GENERATION_WORKFLOW,
        PAUSE_SIGNAL,
        RESUME_SIGNAL,
        SET_MODE_SIGNAL,
        STATUS_QUERY,
        AutopilotDecision,
        AutopilotReport,
        LabAutopilotInput,
        lab_generation_workflow_id,
    )


@workflow.defn(name=LAB_AUTOPILOT_WORKFLOW)
class LabAutopilotWorkflow:
    def __init__(self) -> None:
        self.paused = False
        self.cancel_requested = False
        self.instruction = ""
        self.step = ""
        self.child: ChildWorkflowHandle[Any, Any] | None = None

    @workflow.signal(name=PAUSE_SIGNAL)
    def pause(self) -> None:
        self.paused = True

    @workflow.signal(name=RESUME_SIGNAL)
    def resume(self) -> None:
        self.paused = False

    @workflow.signal(name=CANCEL_SIGNAL)
    async def cancel(self) -> None:
        self.cancel_requested = True
        if self.child is not None:
            await self.child.signal(CANCEL_SIGNAL)

    @workflow.signal(name=AMEND_SIGNAL)
    def amend(self, instruction: str) -> None:
        self.instruction = instruction

    @workflow.signal(name=SET_MODE_SIGNAL)
    def set_mode(self, mode: str) -> None:
        """Another mode takes over at the next decision; what is under way finishes."""
        if mode != "autopilot":
            self.cancel_requested = True

    @workflow.query(name=STATUS_QUERY)
    def status(self) -> dict[str, Any]:
        return {
            "paused": self.paused,
            "cancel_requested": self.cancel_requested,
            "step": self.step,
        }

    def _take_instruction(self) -> str:
        said, self.instruction = self.instruction, ""
        return said

    @workflow.run
    async def run(self, params: LabAutopilotInput) -> str:
        retry = retry_policy(params.retry)
        report = AutopilotReport()
        while True:
            await self._free()
            if self.cancel_requested:
                await self._act(AUTOPILOT_FINISH, params.run_id, params=params, retry=retry)
                return "cancelled"
            report = AutopilotReport(
                step=report.step,
                generation_id=report.generation_id,
                failure=report.failure,
                instruction=self._take_instruction(),
            )
            decision: AutopilotDecision = await workflow.execute_activity(
                AUTOPILOT_DECIDE,
                args=[params.run_id, report],
                start_to_close_timeout=timedelta(seconds=params.submit_timeout_s),
                retry_policy=retry,
                result_type=AutopilotDecision,
            )
            self.step = decision.step
            if decision.do == "end":
                return "ended"
            report = AutopilotReport(step=decision.step)
            if decision.do == "think":
                report = await self._think(params, decision.step, retry)
            elif decision.generation_id is not None:
                report = await self._generate(params, decision, retry)

    async def _free(self) -> None:
        await workflow.wait_condition(lambda: not self.paused or self.cancel_requested)

    async def _act(
        self, name: str, *args: Any, params: LabAutopilotInput, retry: RetryPolicy
    ) -> None:
        await workflow.execute_activity(
            name,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=params.step_timeout_s),
            retry_policy=retry,
        )

    async def _think(
        self, params: LabAutopilotInput, step: str, retry: RetryPolicy
    ) -> AutopilotReport:
        await self._free()
        if self.cancel_requested:
            return AutopilotReport(step=step)
        try:
            await workflow.execute_activity(
                AUTOPILOT_THINK,
                args=[params.run_id, step],
                start_to_close_timeout=timedelta(seconds=params.think_timeout_s),
                retry_policy=retry,
            )
        except ActivityError as err:
            return AutopilotReport(step=step, failure=activity_failure(err)[1])
        return AutopilotReport(step=step)

    async def _generate(
        self, params: LabAutopilotInput, decision: AutopilotDecision, retry: RetryPolicy
    ) -> AutopilotReport:
        """The generation decided, unless a person paused, amended or cancelled meanwhile."""
        gid = decision.generation_id
        assert gid is not None
        await self._free()
        if self.cancel_requested:
            await self._act(LAB_FINISH, gid, "cancelled", None, params=params, retry=retry)
            return AutopilotReport(step=decision.step)
        if said := self._take_instruction():
            await self._act(LAB_AMEND, [gid], said, params=params, retry=retry)
            self.instruction = self.instruction or said  # and for the ones decided later
        self.child = await workflow.start_child_workflow(
            LAB_GENERATION_WORKFLOW,
            params.child(gid),
            id=lab_generation_workflow_id(gid),
            result_type=str,
        )
        try:
            await self.child
        finally:
            self.child = None
        return AutopilotReport(step=decision.step, generation_id=gid)
