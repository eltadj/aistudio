"""Domain exceptions.

Every error raised by studio_core derives from `StudioError` and carries a stable `code`.
The API maps them to RFC 9457 problem details (`application/problem+json`); Temporal uses
the class names of the non-retryable ones (`BudgetExceeded`, `ContentPolicyViolation`,
`InvalidIR`) in its retry policies, so never rename those classes.
"""

from __future__ import annotations

from typing import Any, ClassVar


class StudioError(Exception):
    """Base class. Subclasses set `code`, `status`, `title` and `retryable`."""

    code: ClassVar[str] = "internal_error"
    status: ClassVar[int] = 500
    title: ClassVar[str] = "Internal error"
    retryable: ClassVar[bool] = False

    def __init__(self, detail: str = "", **extra: Any) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.extra = extra

    def to_problem(self, instance: str | None = None) -> dict[str, Any]:
        problem: dict[str, Any] = {
            "type": f"/problems/{self.code}",
            "title": self.title,
            "status": self.status,
            "detail": self.detail,
            "code": self.code,
        }
        if instance:
            problem["instance"] = instance
        for key, value in self.extra.items():
            problem.setdefault(key, value)
        return problem


# ---------------------------------------------------------------- configuration
class ConfigError(StudioError):
    code = "config_error"
    title = "Invalid configuration"


# ---------------------------------------------------------------- requests and lookups
class NotFound(StudioError):
    code = "not_found"
    status = 404
    title = "Resource not found"


class InvalidInput(StudioError):
    code = "invalid_input"
    status = 422
    title = "Invalid input"


class InvalidIR(StudioError):
    code = "invalid_ir"
    status = 422
    title = "Invalid intermediate representation"


class Unauthorized(StudioError):
    code = "unauthorized"
    status = 401
    title = "Authentication required"


class Forbidden(StudioError):
    code = "forbidden"
    status = 403
    title = "Not allowed"


class IdempotencyConflict(StudioError):
    code = "idempotency_conflict"
    status = 409
    title = "Idempotency key reused with a different request"


class AlreadyExists(StudioError):
    code = "already_exists"
    status = 409
    title = "Already exists"


class InvalidStateTransition(StudioError):
    code = "invalid_state_transition"
    status = 409
    title = "Invalid state transition"


# ---------------------------------------------------------------- canon
class ChangeSetInvalid(StudioError):
    code = "change_set_invalid"
    status = 422
    title = "Change set failed validation"


class ChangeSetConflict(StudioError):
    code = "change_set_conflict"
    status = 409
    title = "Change set conflicts with newer canon"


class BranchConflict(StudioError):
    code = "branch_conflict"
    status = 409
    title = "Branch cannot be merged without resolution"


class StaleRevision(StudioError):
    """What a person saves was made from an older copy: somebody, or another tab, changed it."""

    code = "stale_revision"
    status = 409
    title = "Changed elsewhere since it was read"


class EntityIsDraft(StudioError):
    """A draft or candidate entity is not in the canon yet: it has no projected state."""

    code = "entity_is_draft"
    status = 409
    title = "Entity is not in the canon yet"


# ---------------------------------------------------------------- generation and budget
class BudgetExceeded(StudioError):
    code = "budget_exceeded"
    status = 409
    title = "Budget exceeded"


class ConfirmationRequired(StudioError):
    """A paid action above the confirmation threshold was launched without confirming at
    least its estimate (docs/plan.md, section 10, BudgetGuard)."""

    code = "confirmation_required"
    status = 409
    title = "Confirm the estimated cost first"


class CellCheckRequired(StudioError):
    """An image whose composition looks wrong (several subjects, a grid, a near copy, an old
    sheet) was given a sheet cell without the person confirming it (ADR 0008)."""

    code = "cell_check_required"
    status = 409
    title = "Check this image before giving it the cell"


class ContentPolicyViolation(StudioError):
    code = "content_policy_violation"
    status = 422
    title = "Provider refused the content"


class MediaError(StudioError):
    """ffprobe or ffmpeg could not read or convert a file."""

    code = "media_error"
    status = 422
    title = "Unreadable media"


class StorageError(StudioError):
    """The object store (R2, MinIO) failed or is unreachable."""

    code = "storage_error"
    status = 503
    title = "Object storage unavailable"
    retryable = True


class OrchestratorUnavailable(StudioError):
    """Temporal is unreachable: a workflow could not be started or signalled."""

    code = "orchestrator_unavailable"
    status = 503
    title = "Orchestrator unavailable"
    retryable = True


class ProviderError(StudioError):
    code = "provider_error"
    status = 502
    title = "Provider error"

    def __init__(self, detail: str = "", *, retryable: bool | None = None, **extra: Any) -> None:
        super().__init__(detail, **extra)
        # Defaults to the class: RateLimited and ProviderUnavailable are retryable.
        self.is_retryable = type(self).retryable if retryable is None else retryable


class RateLimited(ProviderError):
    code = "rate_limited"
    status = 429
    title = "Provider rate limit"
    retryable = True


class ProviderUnavailable(ProviderError):
    code = "provider_unavailable"
    status = 503
    title = "Provider unavailable"
    retryable = True


class AgentOutputInvalid(StudioError):
    """An agent's answer still failed validation after its last attempt (each attempt is
    sent back the errors of the previous one). `errors` lists what was wrong."""

    code = "agent_output_invalid"
    status = 502
    title = "Claude's answer could not be used"


# ---------------------------------------------------------------- sending to the networks
class BadSignature(StudioError):
    """A message said to come from a service, and nothing proves it."""

    code = "bad_signature"
    status = 401
    title = "Unsigned message"


class DeliveryError(StudioError):
    """A publishing service did not take a post (ADR 0025). What is known of the post decides what
    may be done next, so each case is its own class; only `DeliveryUncertain` may have sent it."""

    code = "delivery_failed"
    status = 502
    title = "The post was not sent"


class DeliveryRefused(DeliveryError):
    """Nothing left, and the same request would be refused again."""

    code = "delivery_refused"
    status = 422
    title = "The post was refused"


class AccessLost(DeliveryError):
    """The key, or the account behind it, is no longer accepted (`whose`: key or account).
    Nothing left."""

    code = "access_lost"
    status = 409
    title = "The account must be connected again"


class QuotaReached(DeliveryError):
    """The service or the network takes no more for now (`retry_after_s` when it says until
    when). Nothing left."""

    code = "delivery_quota"
    status = 429
    title = "No more posts for now"
    retryable = True


class DeliveryUnavailable(DeliveryError):
    """The service did not answer before anything was asked of it. Nothing left."""

    code = "delivery_unavailable"
    status = 503
    title = "The service does not answer"
    retryable = True


class DeliveryUncertain(DeliveryError):
    """The post was asked for and no answer came: it may be on its way. Never send it again
    before having looked for it."""

    code = "delivery_uncertain"
    status = 502
    title = "Nobody knows whether the post left"
