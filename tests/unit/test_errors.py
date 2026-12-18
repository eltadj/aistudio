from __future__ import annotations

from studio_core.errors import BudgetExceeded, NotFound, ProviderError, RateLimited


def test_problem_details() -> None:
    problem = BudgetExceeded("episode 14 would exceed $50", episode_id="e1").to_problem("/x")
    assert problem == {
        "type": "/problems/budget_exceeded",
        "title": "Budget exceeded",
        "status": 409,
        "detail": "episode 14 would exceed $50",
        "code": "budget_exceeded",
        "instance": "/x",
        "episode_id": "e1",
    }


def test_defaults_and_retryability() -> None:
    assert NotFound().detail == "Resource not found"
    assert RateLimited.retryable and not BudgetExceeded.retryable
    assert ProviderError("boom", retryable=True).is_retryable
    # Temporal matches non-retryable errors by class name: these names are a contract.
    assert {BudgetExceeded.__name__} == {"BudgetExceeded"}
