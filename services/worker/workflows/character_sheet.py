"""CharacterSheetWorkflow: the cells of a character sheet, one after the other (docs/plan.md,
section 12 and 17.7 step 7; one generation per cell since ADR 0008).

    for each cell: wait while paused → cancelled? finish it as cancelled
                                      → LabGenerationWorkflow child (id lab-generation-<id>)

Each cell is an ordinary Lab generation run by its own child workflow, under the id the
generation's cancel route signals. `pause` lets the running cell finish and starts no other
until `resume`; `amend` gives an instruction to the cells not started; `cancel` is passed on to
the running cell (it stops if not yet submitted) and ends the cells not started. Deterministic
code only (hard rule 5).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.workflow import ChildWorkflowHandle

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import retry_policy
    from studio_core.lab.orchestration import (
        AMEND_SIGNAL,
        CANCEL_SIGNAL,
        CHARACTER_SHEET_WORKFLOW,
        LAB_AMEND,
        LAB_FINISH,
        LAB_GENERATION_WORKFLOW,
        PAUSE_SIGNAL,
        RESUME_SIGNAL,
        CharacterSheetInput,
        lab_generation_workflow_id,
    )


@workflow.defn(name=CHARACTER_SHEET_WORKFLOW)
class CharacterSheetWorkflow:
    def __init__(self) -> None:
        self.paused = False
        self.cancel_requested = False
        self.instruction = ""
        self.child: ChildWorkflowHandle[Any, Any] | None = None
        self.results: dict[str, str] = {}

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

    @workflow.query
    def status(self) -> dict[str, Any]:
        return {
            "paused": self.paused,
            "cancel_requested": self.cancel_requested,
            "results": dict(self.results),
        }

    @workflow.run
    async def run(self, params: CharacterSheetInput) -> dict[str, str]:
        retry = retry_policy(params.retry)
        for n, gid in enumerate(params.generation_ids):
            await workflow.wait_condition(lambda: not self.paused or self.cancel_requested)
            if self.cancel_requested:
                await workflow.execute_activity(
                    LAB_FINISH,
                    args=[gid, "cancelled", None],
                    start_to_close_timeout=timedelta(seconds=params.step_timeout_s),
                    retry_policy=retry,
                )
                self.results[gid] = "cancelled"
                continue
            if self.instruction:  # for this cell and every one after it
                said, self.instruction = self.instruction, ""
                await workflow.execute_activity(
                    LAB_AMEND,
                    args=[params.generation_ids[n:], said],
                    start_to_close_timeout=timedelta(seconds=params.step_timeout_s),
                    retry_policy=retry,
                )
            self.child = await workflow.start_child_workflow(
                LAB_GENERATION_WORKFLOW,
                params.child(gid),
                id=lab_generation_workflow_id(gid),
                result_type=str,
            )
            try:
                self.results[gid] = str(await self.child)
            finally:
                self.child = None
        return dict(self.results)
