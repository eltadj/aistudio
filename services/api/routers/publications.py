"""An episode sent to the networks (D-07, ADR 0025): its cards, one confirmation for all, then
each post on its own.

Preparing and changing a card sends nothing. What sends, takes back or answers in the creator's
place is for a person only (`HumanDep`), and is written before the worker is told."""

from __future__ import annotations

from collections.abc import Collection
from uuid import UUID

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import HumanDep, LauncherDep, SessionDep, UiConfigDep, UserDep, require_user
from services.api.distribution_schemas import (
    AccountOut,
    EpisodeDistributionOut,
    NewCardIn,
    PublicationEventOut,
    PublicationOut,
    ResolveIn,
    SendIn,
    SentFileOut,
    WriteTextsIn,
)
from services.api.idempotency import IdempotencyDep
from services.api.schemas import AssistEstimateOut, CapUsageOut
from services.api.studio import StudioDep
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.distribution.publications import Changes
from studio_core.distribution.words import PURPOSE
from studio_core.errors import NotFound, OrchestratorUnavailable
from studio_core.lab.launcher import GenerationLauncher
from studio_core.lab.orchestration import wide_version_workflow_id
from studio_core.logging import get_logger
from studio_core.production.script import episode_row

log = get_logger("api.publications")
router = APIRouter(tags=["distribution"], dependencies=[Depends(require_user)])


async def _making_wide(launcher: GenerationLauncher, episode_id: UUID) -> bool:
    try:
        return (await launcher.state(wide_version_workflow_id(episode_id))).running
    except OrchestratorUnavailable:  # the cards are shown all the same
        return False


async def distribution_out(
    s: AsyncSession, deps: StudioDeps, launcher: GenerationLauncher, episode_id: UUID
) -> EpisodeDistributionOut:
    episode = (await episode_row(s, episode_id)).episode
    publications = deps.publications()
    files = await deps.episode_files().of(s, episode)
    cards = await publications.of_episode(s, episode_id)
    having = {c.account.id for c in cards}
    making = False
    if any(f.asset is None for f in files):
        making = await _making_wide(launcher, episode_id)
        if not making:  # it may have ended since the files were read
            files = await deps.episode_files().of(s, episode)
    return EpisodeDistributionOut(
        files=[SentFileOut.of(f, making=making) for f in files],
        cards=[PublicationOut.of(c, publications.config) for c in cards],
        without=[
            AccountOut.of(a)
            for a in await publications.accounts.all(s)
            if files and a.state == "connected" and a.id not in having
        ],
    )


async def publication_out(
    s: AsyncSession, deps: StudioDeps, publication_id: UUID
) -> PublicationOut:
    publications = deps.publications()
    row = await s.get(models.Publication, publication_id, populate_existing=True)
    if row is None:
        raise NotFound(f"publication {publication_id} not found")
    return PublicationOut.of(await publications.card(s, row), publications.config)


# ------------------------------------------------------------------ the cards of an episode
@router.get("/episodes/{episode_id}/distribution", response_model=EpisodeDistributionOut)
async def read_episode_distribution(
    episode_id: UUID, session: SessionDep, deps: StudioDep, launcher: LauncherDep
) -> EpisodeDistributionOut:
    return await distribution_out(session, deps, launcher, episode_id)


@router.post("/episodes/{episode_id}/distribution", response_model=EpisodeDistributionOut)
async def prepare_distribution(
    episode_id: UUID, session: SessionDep, deps: StudioDep, launcher: LauncherDep, user: UserDep
) -> EpisodeDistributionOut:
    """A card for each connected account that has none. Nothing leaves."""
    await deps.publications().prepare(session, episode_id, actor=user)
    return await distribution_out(session, deps, launcher, episode_id)


@router.post(
    "/episodes/{episode_id}/publications", status_code=201, response_model=EpisodeDistributionOut
)
async def add_publication(
    episode_id: UUID,
    body: NewCardIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: UserDep,
) -> EpisodeDistributionOut:
    """One more card: another file, or the same one again."""
    await deps.publications().add(
        session, episode_id, body.account_id, actor=user, file_key=body.file_key, again=body.again
    )
    return await distribution_out(session, deps, launcher, episode_id)


@router.post(
    "/episodes/{episode_id}/distribution/wide",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=EpisodeDistributionOut,
)
async def make_wide_version(
    episode_id: UUID, session: SessionDep, deps: StudioDep, launcher: LauncherDep
) -> EpisodeDistributionOut:
    """The 16:9 version of the episode, made by the studio: free, a minute or two."""
    files = await deps.episode_files().of(session, (await episode_row(session, episode_id)).episode)
    if not any(f.key == "wide" for f in files):
        raise NotFound("this episode has no 16:9 version to make")
    if any(f.key == "wide" and f.asset is None for f in files):
        await launcher.start_wide(episode_id)
    return await distribution_out(session, deps, launcher, episode_id)


# ------------------------------------------------------------------ the words
@router.post("/episodes/{episode_id}/distribution/texts/estimate", response_model=AssistEstimateOut)
async def estimate_texts(
    episode_id: UUID, body: WriteTextsIn, session: SessionDep, deps: StudioDep, ui: UiConfigDep
) -> AssistEstimateOut:
    """What writing the words of these cards would reserve. Claude is not called."""
    words = deps.words()
    prepared = await words.prepare(session, episode_id, body.cards)
    estimate = await words.estimate(prepared, confirm_above_usd=ui.confirm_above_usd)
    blocking = estimate.blocking
    return AssistEstimateOut(
        action=PURPOSE,
        model=prepared.call.model,
        estimated_usd=float(estimate.usd),
        max_usd=float(estimate.usd * words.config.assist.max_attempts),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if blocking is None else blocking.scope,
        requires_confirmation=estimate.requires_confirmation,
        confirm_above_usd=float(estimate.confirm_above_usd),
    )


@router.post("/episodes/{episode_id}/distribution/texts", response_model=EpisodeDistributionOut)
async def write_texts(
    episode_id: UUID,
    body: WriteTextsIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    ui: UiConfigDep,
    user: UserDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Claude writes the words of the cards that wait. They are read before anything leaves."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    words = deps.words()
    prepared = await words.prepare(session, episode_id, body.cards)
    estimate = await words.estimate(prepared, confirm_above_usd=ui.confirm_above_usd)
    estimate.check_confirmation(body.confirm_usd)
    await session.commit()  # nothing is held while Claude writes
    await words.write(prepared, actor=user)
    return await idem.respond(
        session, 200, await distribution_out(session, deps, launcher, episode_id)
    )


# ------------------------------------------------------------------ what a person decides
@router.post("/episodes/{episode_id}/distribution/send", response_model=EpisodeDistributionOut)
async def send_publications(
    episode_id: UUID,
    body: SendIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> EpisodeDistributionOut:
    """« Diffuser »: these cards and no other, exactly as they were read. Said twice, it is said
    once."""
    shown = {c.id: c.fingerprint for c in body.cards}
    agreed = await deps.publications().confirm(session, episode_id, shown, actor=user)
    await _tell(session, launcher, deps, [r.id for r in agreed])
    return await distribution_out(session, deps, launcher, episode_id)


async def _tell(
    session: AsyncSession,
    launcher: GenerationLauncher,
    deps: StudioDeps,
    ids: Collection[UUID],
) -> None:
    """Commits the decision, then has the worker read it. Those it could not be told about wait
    for a confirmation again: nothing leaves hours later without anybody expecting it."""
    await session.commit()
    left = list(ids)
    try:
        while left:
            await launcher.wake_publication(left[0])
            left.pop(0)
    except OrchestratorUnavailable as exc:
        await deps.publications().put_back(left)
        log.warning("distribution.wake_failed", waiting=len(left), detail=exc.detail)
        raise


@router.patch("/publications/{publication_id}", response_model=PublicationOut)
async def edit_publication(
    publication_id: UUID,
    body: Changes,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: UserDep,
) -> PublicationOut:
    """Change a card. A confirmed one waits for a new confirmation."""
    before = await session.get(models.Publication, publication_id)
    scheduled = before is not None and before.state == "scheduled"
    await deps.publications().edit(session, publication_id, body, actor=user)
    await session.commit()
    if scheduled:
        await _nudge(launcher, publication_id)
    return await publication_out(session, deps, publication_id)


@router.delete("/publications/{publication_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_publication(
    publication_id: UUID, session: SessionDep, deps: StudioDep, user: UserDep
) -> None:
    """Put a card aside: nothing goes to this account."""
    await deps.publications().remove(session, publication_id, actor=user)


async def _nudge(launcher: GenerationLauncher, publication_id: UUID) -> None:
    """Whoever waits for this post reads that it no longer leaves. Not told, they read it at its
    hour all the same."""
    try:
        await launcher.wake_publication(publication_id)
    except OrchestratorUnavailable as exc:
        log.warning("distribution.not_woken", detail=exc.detail)


@router.post("/publications/{publication_id}/cancel", response_model=PublicationOut)
async def cancel_publication(
    publication_id: UUID,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> PublicationOut:
    """Take a confirmed post back, if it is not on its network yet."""
    await deps.publications().cancel(publication_id, actor=user)
    await _nudge(launcher, publication_id)
    return await publication_out(session, deps, publication_id)


@router.post("/publications/{publication_id}/retry", response_model=PublicationOut)
async def retry_publication(
    publication_id: UUID,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> PublicationOut:
    """Send again, now, a post that failed: this network alone."""
    await deps.publications().retry(session, publication_id, actor=user)
    await _tell(session, launcher, deps, [publication_id])
    return await publication_out(session, deps, publication_id)


@router.post("/publications/{publication_id}/resolve", response_model=PublicationOut)
async def resolve_publication(
    publication_id: UUID,
    body: ResolveIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> PublicationOut:
    """The studio does not know whether a post is online; a person looked. Not there, it is sent
    again."""
    await deps.publications().resolve(
        session, publication_id, online=body.online, url=body.url, actor=user
    )
    await _tell(session, launcher, deps, [] if body.online else [publication_id])
    return await publication_out(session, deps, publication_id)


@router.get("/publications/{publication_id}/events", response_model=list[PublicationEventOut])
async def publication_events(
    publication_id: UUID, session: SessionDep
) -> list[PublicationEventOut]:
    """The journal of a post, from its start: what was decided, asked, answered and told."""
    if await session.get(models.Publication, publication_id) is None:
        raise NotFound(f"publication {publication_id} not found")
    e = models.PublicationEvent
    rows = await session.scalars(select(e).where(e.publication_id == publication_id).order_by(e.id))
    return [
        PublicationEventOut(at=r.created_at, kind=r.kind, actor=r.actor, data=r.data) for r in rows
    ]
