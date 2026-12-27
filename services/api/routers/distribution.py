"""Publishing on the networks (ADR 0025): the accounts, what leaves and what became of it.

Nothing leaves without a person: every route that sends, sends again or answers in the creator's
place refuses an agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from services.api.deps import SessionDep, UserDep, require_user
from services.api.distribution_schemas import (
    AccountOut,
    CheckIn,
    DistributionOut,
    ServiceOut,
    networks_of,
)
from services.api.studio import StudioDep
from studio_core.deps import StudioDeps
from studio_core.errors import NotFound

router = APIRouter(
    prefix="/distribution", tags=["distribution"], dependencies=[Depends(require_user)]
)


async def _read(session: SessionDep, deps: StudioDeps) -> DistributionOut:
    accounts = deps.accounts()
    return DistributionOut(
        services=[ServiceOut.of(v) for v in await accounts.services(session)],
        networks=networks_of(accounts.config),
        accounts=[AccountOut.of(row) for row in await accounts.all(session)],
    )


@router.get("", response_model=DistributionOut)
async def read_distribution(session: SessionDep, deps: StudioDep) -> DistributionOut:
    """The services, the networks and the accounts, as they were last checked."""
    return await _read(session, deps)


@router.post("/accounts/check", response_model=DistributionOut)
async def check_accounts(
    body: CheckIn, session: SessionDep, deps: StudioDep, user: UserDep
) -> DistributionOut:
    """Ask the services which accounts are connected, now. Free."""
    accounts = deps.accounts()
    if body.service is not None and body.service not in accounts.config.providers:
        raise NotFound(f"unknown service {body.service!r}", field="service")
    await accounts.check(body.service, actor=user)
    return await _read(session, deps)
