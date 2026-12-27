"""PublishWorkflow: one post for one account, from its confirmation to its result (D-06, ADR 0025).

    loop: publish_next (read from the database): what to do, and in how long
            send → publish_send: one try, looked for first if it may have left already
            look → publish_look: what became of it
            end  → published, or a person's turn

Nothing is kept here: a confirmation, a cancellation, a message of the service is written in the
database, then wakes it, or starts it again under the same id. A post scheduled for next month
waits here across every release: a change in this file goes behind `workflow.patched`.
Deterministic code only (hard rule 5)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import activity_failure, heard_within, retry_policy
    from studio_core.lab.orchestration import (
        PUBLISH_LOOK,
        PUBLISH_NEXT,
        PUBLISH_SEND,
        PUBLISH_STOP,
        PUBLISH_WORKFLOW,
        STATUS_QUERY,
        WAKE_SIGNAL,
        PublishInput,
        PublishStep,
    )


@workflow.defn(name=PUBLISH_WORKFLOW)
class PublishWorkflow:
    def __init__(self) -> None:
        self.woken = False
        self.doing = ""

    @workflow.signal(name=WAKE_SIGNAL)
    def wake(self) -> None:
        self.woken = True

    @workflow.query(name=STATUS_QUERY)
    def status(self) -> dict[str, Any]:
        return {"paused": False, "doing": self.doing}

    @workflow.run
    async def run(self, asked: PublishInput) -> None:
        retry = retry_policy(asked.retry)
        soon = timedelta(seconds=asked.step_timeout_s)
        while True:
            self.woken = False
            step: PublishStep = await workflow.execute_activity(
                PUBLISH_NEXT,
                args=[asked.publication_id],
                start_to_close_timeout=soon,
                retry_policy=retry,
                result_type=PublishStep,
            )
            self.doing = step.do
            if step.do == "end":
                if self.woken:  # decided while it was being read
                    continue
                return
            if workflow.info().is_continue_as_new_suggested():
                workflow.continue_as_new(asked)
            if step.wait_s > 0:
                try:
                    await workflow.wait_condition(
                        lambda: self.woken, timeout=timedelta(seconds=step.wait_s)
                    )
                    continue
                except TimeoutError:
                    pass
            sending = step.do == "send"
            try:
                await workflow.execute_activity(
                    PUBLISH_SEND if sending else PUBLISH_LOOK,
                    args=[asked.publication_id],
                    start_to_close_timeout=timedelta(seconds=asked.send_timeout_s)
                    if sending
                    else soon,
                    heartbeat_timeout=heard_within(asked.heartbeat_s) if sending else None,
                    retry_policy=retry,
                )
            except ActivityError as err:
                if sending:  # `look` asks again the next time
                    await workflow.execute_activity(
                        PUBLISH_STOP,
                        args=[asked.publication_id, activity_failure(err)[1].code],
                        start_to_close_timeout=soon,
                        retry_policy=retry,
                    )
