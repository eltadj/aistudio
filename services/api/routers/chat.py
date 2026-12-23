"""Claude's panel (docs/plan.md 14 and 17.3, revision 2; ticket L1-12).

`POST /chat` answers as Server-Sent Events: `message` (the person's message, stored), then
`status` (Claude is thinking), then `message` (Claude's answer with its cards) or `error`
(an RFC 9457 problem), then `done`. A refusal known before Claude is called (a bad
selection, a confirmation or a cap) is an ordinary problem response. Every turn goes through
BudgetGuard (scope `lab`) and shows its estimate first (`POST /chat/estimate`).

A generation card is launched by the person (`POST /chat/messages/{id}/cards/{n}/launch`):
the variants as they were planned and priced, in the conversation's exploration (a new one
when it was asked in the library).

In `production` the showrunner answers about the episode on screen, on its budget (M5-06,
`production/chat.py`); the person's word on its cards is
`POST /chat/messages/{id}/cards/{n}/decision`, which goes through the steps and gates of the
episode.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import (
    BudgetGuardDep,
    DatabaseDep,
    GenerationRunnerDep,
    HumanDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    UserDep,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.launching import check_launch
from services.api.routers.universes import get_universe
from services.api.schemas import (
    AssetOut,
    AssistEstimateOut,
    CapUsageOut,
    ChatCardEstimateOut,
    ChatDecisionIn,
    ChatEstimateIn,
    ChatIn,
    ChatLaunchIn,
    ChatLaunchOut,
    ChatMessageOut,
    ChatModelIn,
    ChatSelectedIn,
    ChatWorkspace,
    ComparedImageOut,
    ComparisonCardOut,
    GenerationCardOut,
    GenerationOut,
    ScriptCardOut,
    ScriptChangeOut,
)
from services.api.studio import StudioDep, wake
from studio_core.agents.prompts import PromptLibrary
from studio_core.assets import AssetService
from studio_core.config import AssetsConfig, LabPresetsConfig, LLMConfig, UiConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.deps import StudioDeps
from studio_core.errors import (
    InvalidInput,
    OrchestratorUnavailable,
    ProviderUnavailable,
    StudioError,
)
from studio_core.lab.assist import AssistService
from studio_core.lab.backends import BackendPool
from studio_core.lab.chat import (
    AssistantContent,
    ChatScope,
    ChatService,
    ComparisonCard,
    GenerationCard,
    PreparedTurn,
    ScriptCard,
    SelectedRef,
    Selection,
    UserContent,
    conversation,
    store_user,
)
from studio_core.lab.generations import GenerationService
from studio_core.lab.orchestration import GenerationFailure
from studio_core.logging import get_logger
from studio_core.media import MediaTools
from studio_core.production.chat import EpisodeChat, EpisodeTurn, script_changes
from studio_core.providers.base import ModelCapabilities
from studio_core.providers.budget import BudgetGuard, Estimate
from studio_core.providers.llm import LLMClient
from studio_core.providers.registry import CapabilityRegistry
from studio_core.settings import Settings

router = APIRouter(tags=["chat"], dependencies=[Depends(require_user)])
log = get_logger("api.chat")

PROBLEMS: dict[int | str, dict[str, Any]] = {
    409: {"description": "confirmation_required or budget_exceeded"},
    503: {"description": "Claude is not configured or unreachable"},
}
STREAM_HEADERS = {"cache-control": "no-cache, no-transform", "x-accel-buffering": "no"}


def chat_service(request: Request, session: AsyncSession, guard: BudgetGuard) -> ChatService:
    """The service on `session`: the request's, or the stream's own once the request ended."""
    state = request.app.state
    settings: Settings = state.settings
    llm: LLMClient | None = getattr(state, "assist_llm", None)
    config: LLMConfig = state.llm_config
    prompts: PromptLibrary = state.prompts
    assets_config: AssetsConfig = state.assets_config
    presets: LabPresetsConfig = state.lab_presets
    ui: UiConfig = state.ui_config
    backends: BackendPool = state.backends
    registry: CapabilityRegistry = state.capabilities
    models_by_media: dict[str, ModelCapabilities] = {}
    for caps in registry.available(
        settings.configured_secrets(), include_fakes=settings.studio_env != "prod"
    ):
        if caps.kind in ("image", "video"):
            models_by_media.setdefault(caps.kind, caps)  # the first, as the composer picks
    return ChatService(
        session,
        assist=AssistService(
            session,
            llm=llm,
            budget=guard,
            config=config,
            models_=settings.agent_models,
            prompts=prompts,
            store=state.store,
        ),
        generations=GenerationService(
            session, state.store, backends, presign_ttl_s=settings.s3_presign_ttl_s
        ),
        assets=AssetService(
            session,
            state.store,
            assets_config,
            presign_ttl_s=settings.s3_presign_ttl_s,
            media=MediaTools(assets_config.media),
        ),
        budget=guard,
        config=config,
        presets=presets,
        ui=ui,
        models_by_media=models_by_media,
    )


def get_chat_service(request: Request, session: SessionDep, guard: BudgetGuardDep) -> ChatService:
    return chat_service(request, session, guard)


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]


def _scope(body: ChatIn) -> ChatScope:
    return ChatScope(
        universe_id=body.universe_id,
        workspace=body.workspace,
        exploration_id=body.exploration_id,
        episode_id=body.episode_id,
    )


def _selection(items: Sequence[ChatSelectedIn]) -> list[SelectedRef]:
    return [SelectedRef(kind=i.kind, id=i.id) for i in items]


async def _prepare(
    body: ChatIn,
    session: AsyncSession,
    service: ChatService,
    deps: StudioDeps,
    *,
    allow_empty: bool,
) -> PreparedTurn | EpisodeTurn:
    scope, picked = _scope(body), _selection(body.selection)
    if body.workspace == "production":
        return await EpisodeChat(deps).prepare(
            session, scope, body.message, picked, mode=body.mode, allow_empty=allow_empty
        )
    return await service.prepare(
        scope, body.message, picked, mode=body.mode, allow_empty=allow_empty
    )


async def _script_card(
    session: AsyncSession, deps: StudioDeps, episode_id: UUID | None, card: ScriptCard
) -> ScriptCardOut:
    open_, price = (
        (False, None)
        if episode_id is None
        else await EpisodeChat(deps).approval(session, episode_id, card)
    )
    return ScriptCardOut(
        **card.model_dump(),
        changes=[
            ScriptChangeOut(
                sign=c.sign,
                subject_id=c.op.subject_id,
                event=c.op.event.model_dump(mode="json"),
            )
            for c in script_changes(card)
        ],
        stale=card.decision is None and not open_,
        estimate=None if price is None else ChatCardEstimateOut.of(price),
    )


async def message_out(
    session: AsyncSession, service: ChatService, deps: StudioDeps, message: models.ChatMessage
) -> ChatMessageOut:
    """A stored message as the panel shows it; a generation card not launched yet carries
    what launching it would cost now."""
    base: dict[str, Any] = {
        "id": message.id,
        "universe_id": message.universe_id,
        "workspace": message.workspace,
        "exploration_id": message.exploration_id,
        "episode_id": message.episode_id,
        "role": message.role,
        "created_at": message.created_at,
    }
    if message.role == "user":
        user = UserContent.model_validate(message.content)
        picked = Selection.model_validate(message.selection or {})
        return ChatMessageOut(
            **base,
            text=user.text,
            prompt_doc=user.prompt_doc,
            mode=user.mode,
            selection=[ChatSelectedIn(kind=s.kind, id=s.id) for s in picked.items],
            cards=[],
            model=None,
            attempts=None,
            cost_usd=None,
            trace_id=None,
        )
    content = AssistantContent.model_validate(message.content)
    ids = {i.asset_id for c in content.cards if isinstance(c, ComparisonCard) for i in c.items}
    assets = (
        {
            a.id: a
            for a in await session.scalars(select(models.Asset).where(models.Asset.id.in_(ids)))
        }
        if ids
        else {}
    )
    cards: list[Any] = []
    for card in content.cards:
        if isinstance(card, GenerationCard):
            estimate = None
            if card.launched_at is None:
                estimate = ChatCardEstimateOut.of(await service.card_estimate(card))
            cards.append(
                GenerationCardOut(
                    **card.model_dump(), estimate=estimate, total_usd=float(card.estimated_usd)
                )
            )
        elif isinstance(card, ScriptCard):
            cards.append(await _script_card(session, deps, message.episode_id, card))
        elif not isinstance(card, ComparisonCard):
            cards.append(card)
        else:
            cards.append(
                ComparisonCardOut(
                    **card.model_dump(exclude={"items"}),
                    items=[
                        ComparedImageOut(**i.model_dump(), asset=AssetOut.of(assets[i.asset_id]))
                        for i in card.items
                    ],
                )
            )
    return ChatMessageOut(
        **base,
        text=content.text,
        prompt_doc=None,
        mode=None,
        selection=[],
        cards=cards,
        model=content.model,
        attempts=content.attempts,
        cost_usd=content.cost_usd,
        trace_id=content.trace_id,
    )


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post("/chat/estimate", response_model=AssistEstimateOut)
async def estimate_chat(
    body: ChatEstimateIn,
    session: SessionDep,
    service: ChatServiceDep,
    deps: StudioDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> AssistEstimateOut:
    """What a turn would reserve with this selection, the caps it draws on and whether it
    needs a confirmation. Claude is not called; nothing is written."""
    turn = await _prepare(body, session, service, deps, allow_empty=True)
    if isinstance(turn, EpisodeTurn):
        estimate, cost = await EpisodeChat(deps).price(turn)
        model, most = cost.model, cost.max_usd
    else:
        usd = service.estimate_usd(turn)
        estimate = await guard.estimate_usd(
            usd, confirm_above_usd=ui.confirm_above_usd, scope="lab"
        )
        model, most = turn.call.model, usd * service.config.assist.max_attempts
    blocking = estimate.blocking
    return AssistEstimateOut(
        action="chat",
        model=model,
        estimated_usd=float(estimate.usd),
        max_usd=float(most),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if blocking is None else blocking.scope,
        requires_confirmation=estimate.requires_confirmation,
        confirm_above_usd=float(estimate.confirm_above_usd),
    )


@router.post(
    "/chat",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {}}, "description": "message, status, done"},
        **PROBLEMS,
    },
)
async def chat(
    body: ChatIn,
    request: Request,
    session: SessionDep,
    service: ChatServiceDep,
    deps: StudioDep,
    guard: BudgetGuardDep,
    db: DatabaseDep,
) -> StreamingResponse:
    """Send a message to Claude. Events: `message` (a `ChatMessageOut`: the person's, then
    Claude's with its cards), `status` (`{"state": "thinking"}`), `error` (a problem),
    `done`. Above `confirm_above_usd` the body confirms at least the estimate."""
    turn = await _prepare(body, session, service, deps, allow_empty=False)
    if isinstance(turn, EpisodeTurn):
        estimate, _ = await EpisodeChat(deps).price(turn)
        check_launch(estimate, body.confirm_usd)
    else:
        await service.check_budget(turn, body.confirm_usd)
    if service.assist.llm is None:
        raise ProviderUnavailable(
            "Claude is not configured here (ANTHROPIC_API_KEY is not set)", retryable=False
        )
    sent = await store_user(session, turn)
    user_out = await message_out(session, service, deps, sent)
    await session.commit()  # the person's message stays, whatever Claude answers
    path = request.url.path
    return StreamingResponse(
        _answer(request, db, guard, deps, turn, user_out, path),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )


async def _answer(
    request: Request,
    db: Database,
    guard: BudgetGuard,
    deps: StudioDeps,
    turn: PreparedTurn | EpisodeTurn,
    user_out: ChatMessageOut,
    path: str,
) -> AsyncIterator[str]:
    yield sse("message", user_out.model_dump(mode="json"))
    yield sse("status", {"state": "thinking"})
    try:
        # The showrunner may look things up for minutes: no session is held meanwhile.
        told = await EpisodeChat(deps).answer(turn) if isinstance(turn, EpisodeTurn) else None
        async with db.session() as session:
            service = chat_service(request, session, guard)
            if isinstance(turn, EpisodeTurn):
                answer = await session.get_one(models.ChatMessage, told)
            else:
                answer = await service.answer(turn)
            out = await message_out(session, service, deps, answer)
        yield sse("message", out.model_dump(mode="json"))
    except StudioError as exc:
        log.warning("chat.failed", code=exc.code, detail=exc.detail)
        yield sse("error", exc.to_problem(instance=path))
    yield sse("done", {})


@router.get("/chat/messages", response_model=list[ChatMessageOut])
async def list_messages(
    session: SessionDep,
    service: ChatServiceDep,
    deps: StudioDep,
    universe_id: UUID,
    workspace: ChatWorkspace,
    exploration_id: UUID | None = None,
    episode_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[ChatMessageOut]:
    """The conversation of a universe's workspace, with its exploration or its episode (or
    neither), oldest first: its last `limit` messages."""
    await get_universe(session, universe_id)
    scope = ChatScope(
        universe_id=universe_id,
        workspace=workspace,
        exploration_id=exploration_id,
        episode_id=episode_id,
    )
    return [
        await message_out(session, service, deps, m)
        for m in await conversation(session, scope, limit=limit)
    ]


@router.put(
    "/chat/messages/{message_id}/cards/{card_index}/model",
    response_model=ChatMessageOut,
)
async def change_card_model(
    message_id: UUID,
    card_index: int,
    body: ChatModelIn,
    session: SessionDep,
    service: ChatServiceDep,
    deps: StudioDep,
    user: HumanDep,
) -> ChatMessageOut:
    """The images of a card by another model, or at another quality: planned and priced again,
    nothing is launched. 409 once the card was launched."""
    message = await service.change_model(message_id, card_index, body.backend_id, body.params)
    return await message_out(session, service, deps, message)


@router.post(
    "/chat/messages/{message_id}/cards/{card_index}/launch",
    status_code=202,
    response_model=ChatLaunchOut,
    responses=PROBLEMS,
)
async def launch_card(
    message_id: UUID,
    card_index: int,
    body: ChatLaunchIn,
    session: SessionDep,
    service: ChatServiceDep,
    deps: StudioDep,
    runner: GenerationRunnerDep,
    launcher: LauncherDep,
    user: UserDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """« Lancer »: one generation per launchable variant of a generation card, in the
    conversation's exploration, or in a new one for a card asked in the library
    (Idempotency-Key required). Above `confirm_above_usd`, the
    body confirms at least the card's total; a cap it would overshoot refuses it."""
    if idem.key is None:
        raise InvalidInput("a launch needs an Idempotency-Key header", field="Idempotency-Key")
    if (replay := await idem.replay(session)) is not None:
        return replay
    launched = await service.launch(
        message_id, card_index, confirm_usd=body.confirm_usd, created_by=user
    )
    out = ChatLaunchOut(
        message=await message_out(session, service, deps, launched.message),
        generations=[GenerationOut.of(g, []) for g in launched.generations],
    )
    response = await idem.respond(session, 202, out)
    await session.commit()  # the workflows read the rows: they must exist before the start
    for generation in launched.generations:
        try:
            await launcher.start(generation.id)
        except OrchestratorUnavailable as exc:
            await session.execute(
                delete(models.IdempotencyKey).where(
                    models.IdempotencyKey.principal == idem.principal,
                    models.IdempotencyKey.key == idem.key,
                )
            )
            await session.commit()
            await runner.finish(
                generation.id,
                "failed",
                GenerationFailure(code=exc.code, message=exc.detail, retryable=True),
            )
            log.warning("chat.launch_failed", generation_id=str(generation.id), detail=exc.detail)
    return response


@router.post(
    "/chat/messages/{message_id}/cards/{card_index}/decision",
    status_code=202,
    response_model=ChatMessageOut,
    responses=PROBLEMS,
)
async def decide_card(
    message_id: UUID,
    card_index: int,
    body: ChatDecisionIn,
    session: SessionDep,
    service: ChatServiceDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """The person's word on a card of the showrunner: a script approved (its changes enter the
    episode's branch and its shot list starts) or put under review, images or clips made again,
    or the proposal refused. 409 when the script changed since."""
    if (replay := await idem.replay(session)) is not None:
        return replay

    def check(estimate: Estimate) -> None:
        check_launch(estimate, body.confirm_usd)

    decided = await EpisodeChat(deps).decide(
        session, message_id, card_index, body.decision, by=user, check=check
    )
    response = await idem.respond(session, 202, await message_out(session, service, deps, decided))
    if body.decision == "approve" and decided.episode_id is not None:
        await wake(session, launcher, deps, decided.episode_id, idem=idem)
    return response
