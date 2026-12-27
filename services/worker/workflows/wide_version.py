"""WideVersionWorkflow: the horizontal version of a published episode, made once by FFmpeg (D-02).
One per episode at a time. Deterministic code only (hard rule 5)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import heard_within, retry_policy
    from studio_core.lab.orchestration import (
        DISTRIBUTION_WIDEN,
        STATUS_QUERY,
        WIDE_VERSION_WORKFLOW,
        WideVersionInput,
    )


@workflow.defn(name=WIDE_VERSION_WORKFLOW)
class WideVersionWorkflow:
    @workflow.run
    async def run(self, asked: WideVersionInput) -> str:
        made: str = await workflow.execute_activity(
            DISTRIBUTION_WIDEN,
            args=[asked.episode_id],
            start_to_close_timeout=timedelta(seconds=asked.make_timeout_s),
            heartbeat_timeout=heard_within(asked.heartbeat_s),
            retry_policy=retry_policy(asked.retry),
            result_type=str,
        )
        return made

    @workflow.query(name=STATUS_QUERY)
    def status(self) -> dict[str, Any]:
        return {"paused": False}
