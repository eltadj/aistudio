"""Publishing on the networks (ADR 0025): the accounts, what leaves and what became of it.

Nothing leaves without a person: every route that sends, sends again or answers in the creator's
place refuses an agent."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status

from services.api.deps import LauncherDep, SessionDep, SettingsDep, UserDep, require_user
from services.api.distribution_schemas import (
    AccountOut,
    CheckIn,
    DistributionOut,
    ServiceOut,
    networks_of,
)
from services.api.studio import StudioDep
from studio_core.deps import StudioDeps
from studio_core.distribution.messages import Messages
from studio_core.errors import InvalidInput, NotFound, OrchestratorUnavailable
from studio_core.lab.orchestration import WAKE_SIGNAL, publish_workflow_id
from studio_core.logging import get_logger

router = APIRouter(
    prefix="/distribution", tags=["distribution"], dependencies=[Depends(require_user)]
)

# The one door without a sign-in: the signature of the message is its proof (`Messages`).
webhooks = APIRouter(prefix="/distribution/webhooks", tags=["distribution"])
MAX_MESSAGE_BYTES = 256 * 1024
log = get_logger("api.distribution")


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


@webhooks.post("/zernio", status_code=status.HTTP_204_NO_CONTENT, include_in_schema=False)
async def hear_zernio(
    request: Request, deps: StudioDep, settings: SettingsDep, launcher: LauncherDep
) -> None:
    """What became of a post, told by Zernio. Signed, and heard once."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_MESSAGE_BYTES:
            raise InvalidInput("the message is too large")
    heard = await Messages(deps, settings).zernio(request.headers, bytes(body))
    if heard.publication_id is None:
        return
    try:  # whoever follows this post reads it again; without them, it is written all the same
        await launcher.signal(publish_workflow_id(heard.publication_id), WAKE_SIGNAL)
    except OrchestratorUnavailable as exc:
        log.warning("distribution.not_woken", detail=exc.detail)
