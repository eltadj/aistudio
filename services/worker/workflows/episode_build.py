"""EpisodeBuildWorkflow: an episode, from its script to its publication (docs/plan.md, section
12; ticket M5-03, ADR 0014).

    loop: episode_next (read from the database)
            generation → LabGenerationWorkflow child: a key image, a line said for now
            clip       → GenerateUnitWorkflow child
            think      → episode_think: the script, the shot list
            make       → episode_make: the animatic, the publication
          until one of them ends, or a decision wakes it

Nothing left to start and nothing under way: the workflow ends. A gate, a launch, a choice is
written in the database, then wakes it (or starts it again under the same id), so a restarted
worker or a new version of the studio interrupts no wait. Every signal only says « read again »;
`cancel` also stops what waits. Deterministic code only (hard rule 5).
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import (
    ActivityError,
    ApplicationError,
    ChildWorkflowError,
    WorkflowAlreadyStartedError,
)
from temporalio.workflow import ChildWorkflowHandle

with workflow.unsafe.imports_passed_through():
    from services.worker.workflows.common import activity_failure, heard_within, retry_policy
    from studio_core.lab.orchestration import (
        AMEND_SIGNAL,
        CANCEL_SIGNAL,
        EPISODE_BUILD_WORKFLOW,
        EPISODE_FAILED,
        EPISODE_MAKE,
        EPISODE_NEXT,
        EPISODE_STOP,
        EPISODE_THINK,
        GENERATE_UNIT_WORKFLOW,
        LAB_GENERATION_WORKFLOW,
        PAUSE_SIGNAL,
        REGENERATE_SIGNAL,
        REPLACE_REFERENCE_SIGNAL,
        RESUME_SIGNAL,
        SET_MODE_SIGNAL,
        STATUS_QUERY,
        WAKE_SIGNAL,
        BuildJob,
        EpisodeBuildInput,
        EpisodePlan,
        generate_unit_workflow_id,
        lab_generation_workflow_id,
    )

MAX_TRIES = 3  # the same job asked again and again without a decision: wait for a person


@workflow.defn(name=EPISODE_BUILD_WORKFLOW)
class EpisodeBuildWorkflow:
    def __init__(self) -> None:
        self.woken = False
        self.cancel_requested = False
        self.plan = EpisodePlan(status="")
        self.running: dict[str, asyncio.Task[None]] = {}
        self.children: dict[str, ChildWorkflowHandle[Any, Any]] = {}
        self.tries: dict[str, int] = {}

    # ------------------------------------------------------------------ signals
    @workflow.signal(name=WAKE_SIGNAL)
    def wake(self) -> None:
        self.woken = True
        self.tries.clear()

    @workflow.signal(name=CANCEL_SIGNAL)
    def cancel(self) -> None:
        self.cancel_requested = True

    @workflow.signal(name=PAUSE_SIGNAL)
    def pause(self) -> None:
        self.wake()

    @workflow.signal(name=RESUME_SIGNAL)
    def resume(self) -> None:
        self.wake()

    @workflow.signal(name=AMEND_SIGNAL)
    def amend(self, instruction: str = "") -> None:
        self.wake()

    @workflow.signal(name=REPLACE_REFERENCE_SIGNAL)
    def replace_reference(self, unit_id: str = "") -> None:
        self.wake()

    @workflow.signal(name=REGENERATE_SIGNAL)
    def regenerate(self, shot_id: str = "") -> None:
        self.wake()

    @workflow.signal(name=SET_MODE_SIGNAL)
    def set_mode(self, mode: str = "") -> None:
        self.wake()

    @workflow.query(name=STATUS_QUERY)
    def status(self) -> dict[str, Any]:
        return {
            "phase": self.plan.status,
            "paused": self.plan.paused,
            "running": list(self.running),
            "cancel_requested": self.cancel_requested,
        }

    # ------------------------------------------------------------------ the loop
    @workflow.run
    async def run(self, params: EpisodeBuildInput) -> str:
        while True:
            self.woken = False
            if self.cancel_requested:
                self.cancel_requested = False
                await self._act(params, EPISODE_STOP, params.episode_id)
                for child in list(self.children.values()):
                    try:
                        await child.signal(CANCEL_SIGNAL)
                    except ApplicationError:  # it ended in the meantime
                        workflow.logger.info("a child ended before its cancel")
            draining = workflow.info().is_continue_as_new_suggested()
            if draining and not self.running:
                workflow.continue_as_new(params)
            if not draining:
                self.plan = await self._next(params)
                for job in self.plan.jobs:
                    if job.key not in self.running:
                        self._start(params, job)
            if not self.running:
                if self.woken or self.cancel_requested or draining:
                    continue
                return self.plan.status
            await workflow.wait_condition(
                lambda: (
                    self.woken
                    or self.cancel_requested
                    or any(task.done() for task in self.running.values())
                )
            )
            for key in [k for k, task in self.running.items() if task.done()]:
                self.running.pop(key).result()

    async def _next(self, params: EpisodeBuildInput) -> EpisodePlan:
        held = [key for key, n in self.tries.items() if n >= MAX_TRIES]
        plan: EpisodePlan = await workflow.execute_activity(
            EPISODE_NEXT,
            args=[params.episode_id, [*self.running, *held]],
            start_to_close_timeout=timedelta(seconds=params.submit_timeout_s),
            retry_policy=retry_policy(params.retry),
            result_type=EpisodePlan,
        )
        return plan

    def _start(self, params: EpisodeBuildInput, job: BuildJob) -> None:
        self.tries[job.key] = self.tries.get(job.key, 0) + 1
        self.running[job.key] = asyncio.create_task(self._do(params, job))

    async def _do(self, params: EpisodeBuildInput, job: BuildJob) -> None:
        if job.kind == "generation":
            await self._child(
                job,
                LAB_GENERATION_WORKFLOW,
                params.generation(job.target),
                lab_generation_workflow_id(job.target),
            )
            return
        if job.kind == "clip":
            await self._child(
                job,
                GENERATE_UNIT_WORKFLOW,
                params.unit(job.target),
                generate_unit_workflow_id(job.target),
            )
            return
        think = job.kind == "think"
        try:
            await workflow.execute_activity(
                EPISODE_THINK if think else EPISODE_MAKE,
                args=[params.episode_id, job.target],
                start_to_close_timeout=timedelta(
                    seconds=params.think_timeout_s if think else params.make_timeout_s
                ),
                heartbeat_timeout=heard_within(params.heartbeat_s),
                retry_policy=retry_policy(params.retry),
            )
        except ActivityError as err:
            failure = activity_failure(err)[1]
            await self._act(params, EPISODE_FAILED, params.episode_id, job.target, failure)

    async def _child(self, job: BuildJob, name: str, params: Any, workflow_id: str) -> None:
        """What a child could not do is written on its generation or its take."""
        try:
            child = await workflow.start_child_workflow(
                name, params, id=workflow_id, result_type=str
            )
            self.children[job.key] = child
            await child
        except (ChildWorkflowError, WorkflowAlreadyStartedError) as err:
            workflow.logger.warning("child workflow failed: %s", err)
        finally:
            self.children.pop(job.key, None)

    async def _act(self, params: EpisodeBuildInput, name: str, *args: Any) -> None:
        await workflow.execute_activity(
            name,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=params.step_timeout_s),
            retry_policy=retry_policy(params.retry),
        )
