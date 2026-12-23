"""NightlyWorkflow: what the studio does on its own each night (docs/plan.md, section 15;
ADR 0019). Started by the schedule the worker keeps (`services/worker/schedules.py`).

    learn         free: it reads the decisions of the day
    trials_open   the video models to try, within what a person allowed (M9-07); none by default
                  → ModelTrialsWorkflow child, when there is something to film

Deterministic code only (hard rule 5)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import retry_policy
    from studio_core.lab.orchestration import (
        LEARN,
        MODEL_TRIALS_WORKFLOW,
        NIGHTLY_WORKFLOW,
        TRIALS_OPEN,
        NightlyInput,
        TrialClip,
        model_trials_workflow_id,
    )


@workflow.defn(name=NIGHTLY_WORKFLOW)
class NightlyWorkflow:
    @workflow.run
    async def run(self, asked: NightlyInput) -> None:
        await workflow.execute_activity(
            LEARN,
            start_to_close_timeout=timedelta(seconds=asked.learn_timeout_s),
            retry_policy=retry_policy(asked.retry),
        )
        clips: list[TrialClip] = await workflow.execute_activity(
            TRIALS_OPEN,
            start_to_close_timeout=timedelta(seconds=asked.trials.submit_timeout_s),
            retry_policy=retry_policy(asked.retry),
            result_type=list[TrialClip],
        )
        if clips:
            await workflow.execute_child_workflow(
                MODEL_TRIALS_WORKFLOW,
                replace(asked.trials, clips=clips),
                id=model_trials_workflow_id(workflow.info().run_id),
            )
