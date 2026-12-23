"""GenerateUnitWorkflow: one clip of an episode, from its take to a verdict (docs/plan.md,
sections 12 and 13; ticket M5-02).

    loop: unit_next (read from the takes of the clip)
            generate → LabGenerationWorkflow child, on the take's generation
            perceive → unit_perceive: its last image, its checks
            repair   → unit_repair: it failed them, in Autopilot: a repair, or a person
            end      → accepted, waiting for a person, given up, or cancelled

Nothing is kept here but `cancel`: a take is where the database says it is, so the workflow can
be started again at any time and carries on. A provider failure that may pass is asked again on
the same take after a pause. Deterministic code only (hard rule 5).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError
from temporalio.workflow import ChildWorkflowHandle

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import activity_failure, heard_within, retry_policy
    from studio_core.lab.orchestration import (
        CANCEL_SIGNAL,
        GENERATE_UNIT_WORKFLOW,
        LAB_GENERATION_WORKFLOW,
        STATUS_QUERY,
        UNIT_NEXT,
        UNIT_PERCEIVE,
        UNIT_REPAIR,
        GenerateUnitInput,
        UnitStep,
        lab_generation_workflow_id,
    )


@workflow.defn(name=GENERATE_UNIT_WORKFLOW)
class GenerateUnitWorkflow:
    def __init__(self) -> None:
        self.cancel_requested = False
        self.phase = ""
        self.child: ChildWorkflowHandle[Any, Any] | None = None

    @workflow.signal(name=CANCEL_SIGNAL)
    async def cancel(self) -> None:
        self.cancel_requested = True
        if self.child is not None:
            await self.child.signal(CANCEL_SIGNAL)

    @workflow.query(name=STATUS_QUERY)
    def status(self) -> dict[str, Any]:
        return {"phase": self.phase, "cancel_requested": self.cancel_requested}

    @workflow.run
    async def run(self, params: GenerateUnitInput) -> str:
        retry = retry_policy(params.retry)
        asked: str | None = None
        while True:
            step: UnitStep = await workflow.execute_activity(
                UNIT_NEXT,
                args=[params.unit_id, self.cancel_requested],
                start_to_close_timeout=timedelta(seconds=params.submit_timeout_s),
                retry_policy=retry,
                result_type=UnitStep,
            )
            self.phase = step.do
            if step.do == "end":
                return step.outcome
            if step.do == "generate" and step.generation_id is not None:
                if asked == step.generation_id:  # the same take again: let the failure pass
                    await workflow.sleep(timedelta(seconds=params.retry.max_interval_s))
                asked = step.generation_id
                self.child = await workflow.start_child_workflow(
                    LAB_GENERATION_WORKFLOW,
                    params.child(step.generation_id),
                    id=lab_generation_workflow_id(step.generation_id),
                    result_type=str,
                )
                if self.cancel_requested:
                    await self.child.signal(CANCEL_SIGNAL)
                try:
                    await self.child
                finally:
                    self.child = None
            elif step.do in ("perceive", "repair"):
                try:
                    await workflow.execute_activity(
                        UNIT_PERCEIVE if step.do == "perceive" else UNIT_REPAIR,
                        args=[step.take_id],
                        start_to_close_timeout=timedelta(seconds=params.perceive_timeout_s),
                        heartbeat_timeout=heard_within(params.heartbeat_s),
                        retry_policy=retry,
                        result_type=str,
                    )
                except ActivityError as err:
                    return activity_failure(err)[1].code
