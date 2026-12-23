"""What the studio's workflows share. Deterministic code only (hard rule 5)."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, TimeoutError

with workflow.unsafe.imports_passed_through():
    from studio_core.lab.orchestration import (
        NON_RETRYABLE_ERRORS,
        GenerationFailure,
        RetryInput,
    )


def retry_policy(r: RetryInput) -> RetryPolicy:
    return RetryPolicy(
        initial_interval=timedelta(seconds=r.initial_interval_s),
        backoff_coefficient=r.backoff,
        maximum_interval=timedelta(seconds=r.max_interval_s),
        maximum_attempts=r.max_attempts,
        non_retryable_error_types=list(NON_RETRYABLE_ERRORS),
    )


def heard_within(seconds: float) -> timedelta | None:
    """How long a step may say nothing before another worker takes it (`guarded` says it)."""
    return timedelta(seconds=seconds) if seconds else None


def activity_failure(err: ActivityError) -> tuple[str, GenerationFailure]:
    """The class name of the error an activity ended with, and the failure to record."""
    cause = err.cause
    if isinstance(cause, ApplicationError):
        details = cause.details[0] if cause.details else None
        return cause.type or "", GenerationFailure.of(details, cause.message)
    if isinstance(cause, TimeoutError):
        return "TimeoutError", GenerationFailure("timeout", str(cause), retryable=True)
    return "", GenerationFailure("internal_error", str(cause or err))
