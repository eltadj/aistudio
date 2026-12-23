"""ModelTrialsWorkflow: the trial clips of the video models, filmed then judged (docs/plan.md 15;
ADR 0020). Started from « Qualité » by a person, or by the night within what they allowed.

    for each clip, a few at once:
        LabGenerationWorkflow child (id lab-generation-<id>)
        → trial_judge (Claude looks at it, the marks of the models are written)

A clip that cannot be filmed or judged is written as such by `trial_judge`, and the others go on.
Deterministic code only (hard rule 5)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError, ChildWorkflowError

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import heard_within, retry_policy
    from studio_core.lab.orchestration import (
        LAB_GENERATION_WORKFLOW,
        MODEL_TRIALS_WORKFLOW,
        TRIAL_JUDGE,
        ModelTrialsInput,
        TrialClip,
        lab_generation_workflow_id,
    )


@workflow.defn(name=MODEL_TRIALS_WORKFLOW)
class ModelTrialsWorkflow:
    @workflow.run
    async def run(self, asked: ModelTrialsInput) -> None:
        places = asyncio.Semaphore(asked.at_once)

        async def one(clip: TrialClip) -> None:
            async with places:
                await self._try(asked, clip)

        await asyncio.gather(*(one(clip) for clip in asked.clips))

    async def _try(self, asked: ModelTrialsInput, clip: TrialClip) -> None:
        try:
            await workflow.execute_child_workflow(
                LAB_GENERATION_WORKFLOW,
                asked.child(clip.generation_id),
                id=lab_generation_workflow_id(clip.generation_id),
                result_type=str,
            )
        except ChildWorkflowError:
            workflow.logger.warning("a trial clip broke: %s", clip.generation_id)
        try:
            await workflow.execute_activity(
                TRIAL_JUDGE,
                args=[clip.trial_id],
                start_to_close_timeout=timedelta(seconds=asked.perceive_timeout_s),
                heartbeat_timeout=heard_within(asked.heartbeat_s),
                retry_policy=retry_policy(asked.retry),
                result_type=str,
            )
        except ActivityError:  # the next night tries it again
            workflow.logger.warning("a trial clip was not judged: %s", clip.trial_id)
