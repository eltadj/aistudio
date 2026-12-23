"""NightlyWorkflow: what the studio does on its own each night (docs/plan.md, section 15;
ADR 0019). Started by the schedule the worker keeps (`services/worker/schedules.py`).

    learn    free: it reads the decisions of the day

Deterministic code only (hard rule 5)."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import retry_policy
    from studio_core.lab.orchestration import LEARN, NIGHTLY_WORKFLOW, NightlyInput


@workflow.defn(name=NIGHTLY_WORKFLOW)
class NightlyWorkflow:
    @workflow.run
    async def run(self, asked: NightlyInput) -> None:
        await workflow.execute_activity(
            LEARN,
            start_to_close_timeout=timedelta(seconds=asked.learn_timeout_s),
            retry_policy=retry_policy(asked.retry),
        )
