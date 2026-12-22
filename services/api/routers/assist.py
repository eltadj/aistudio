"""One-shot Claude actions of the Lab (docs/plan.md 16, revision 2; ticket L1-05).

Each action is a typed proposal: the person applies it (a profile revision, a prompt, the
suggested tags), never the route. Every call goes through BudgetGuard (scope `lab`); an
answer that stays invalid after its attempts is a 502 `agent_output_invalid` listing the
errors. `POST /assist/estimate` prices any action without calling Claude.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from services.api.deps import (
    BackendsDep,
    BudgetGuardDep,
    SessionDep,
    SettingsDep,
    UiConfigDep,
    get_object_store,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.schemas import (
    AssistEstimateOut,
    AssistIn,
    AssistRunOut,
    CapUsageOut,
    CompareIdentityIn,
    CompareIdentityOut,
    DialogueLineOut,
    IdentityAspectOut,
    ImprovePromptIn,
    ImprovePromptOut,
    LocationDirectionOut,
    LocationDirectionsIn,
    LocationDirectionsOut,
    StructureProfileIn,
    StructureProfileOut,
    StyleDirectionOut,
    StyleDirectionsIn,
    StyleDirectionsOut,
    StyleGuideIn,
    StyleGuideOut,
    SuggestedTagsOut,
    SuggestTagsIn,
    SuggestTagsOut,
    VoiceBriefIn,
    VoiceBriefOut,
    VoiceDialogueIn,
    VoiceDialogueOut,
)
from studio_core.agents.prompts import PromptLibrary
from studio_core.agents.structured import AgentRun
from studio_core.assets.storage import ObjectStore
from studio_core.config import LLMConfig
from studio_core.lab.assist import AssistService, Prepared
from studio_core.lab.backends import BackendPool
from studio_core.providers.budget import BudgetGuard, Estimate
from studio_core.providers.llm import LLMClient

router = APIRouter(tags=["assist"], dependencies=[Depends(require_user)])

PROBLEMS: dict[int | str, dict[str, Any]] = {
    409: {"description": "confirmation_required or budget_exceeded"},
    502: {"description": "agent_output_invalid: still invalid after the last attempt"},
    503: {"description": "Claude is not configured or unreachable"},
}


def get_assist_service(
    request: Request,
    session: SessionDep,
    guard: BudgetGuardDep,
    settings: SettingsDep,
    store: Annotated[ObjectStore, Depends(get_object_store)],
) -> AssistService:
    llm: LLMClient | None = getattr(request.app.state, "assist_llm", None)
    config: LLMConfig = request.app.state.llm_config
    prompts: PromptLibrary = request.app.state.prompts
    return AssistService(
        session,
        llm=llm,
        budget=guard,
        config=config,
        models_=settings.agent_models,
        prompts=prompts,
        store=store,
    )


AssistServiceDep = Annotated[AssistService, Depends(get_assist_service)]


async def _prepare(
    body: AssistIn,
    service: AssistService,
    backends: BackendPool,
) -> Prepared[Any, Any]:
    match body:
        case StructureProfileIn():
            return await service.prepare_structure_profile(
                body.entity_id,
                description=body.description,
                asset_ids=body.asset_ids,
                mode=body.mode,
            )
        case ImprovePromptIn():
            media, model = "image", None
            if body.backend_id is not None:
                caps = backends.capabilities(body.backend_id)
                media = "video" if caps.kind == "video" else "image"
                model = caps.model or body.backend_id
            return await service.prepare_improve_prompt(
                body.universe_id,
                body.prompt_doc,
                goal=body.goal,
                media=media,  # type: ignore[arg-type]
                model=model,
                mode=body.mode,
            )
        case SuggestTagsIn():
            return await service.prepare_suggest_tags(body.output_ids)
        case VoiceBriefIn():
            return await service.prepare_voice_brief(
                body.entity_id, notes=body.notes, mode=body.mode
            )
        case VoiceDialogueIn():
            return await service.prepare_voice_dialogue(
                body.universe_id,
                [(s.name, s.entity_id) for s in body.speakers],
                count=body.count,
                notes=body.notes,
                mode=body.mode,
            )
        case CompareIdentityIn():
            return await service.prepare_compare_identity(
                body.entity_id, body.asset_id, mode=body.mode
            )
        case LocationDirectionsIn():
            return await service.prepare_location_directions(
                body.entity_id, count=body.count, notes=body.notes, mode=body.mode
            )
        case StyleDirectionsIn():
            return await service.prepare_style_directions(
                body.universe_id, idea=body.idea, count=body.count, mode=body.mode
            )
        case StyleGuideIn():
            return await service.prepare_style_guide(
                body.universe_id, body.asset_ids, mode=body.mode
            )


async def _estimate(
    service: AssistService, prepared: Prepared[Any, Any], guard: BudgetGuard, confirm_above: Decimal
) -> tuple[Decimal, Estimate]:
    priced = service.estimate(prepared)
    estimate = await guard.estimate_usd(priced.usd, confirm_above_usd=confirm_above, scope="lab")
    return priced.max_usd, estimate


async def _run(
    body: AssistIn,
    service: AssistService,
    backends: BackendPool,
    guard: BudgetGuard,
    confirm_above: Decimal,
) -> AgentRun[Any]:
    prepared = await _prepare(body, service, backends)
    _, estimate = await _estimate(service, prepared, guard, confirm_above)
    estimate.check_confirmation(body.confirm_usd)
    return await service.run(prepared)


def _run_fields(run: AgentRun[Any]) -> dict[str, Any]:
    return AssistRunOut(
        model=run.model, attempts=run.attempts, cost_usd=float(run.cost_usd), trace_id=run.trace_id
    ).model_dump()


@router.post("/assist/estimate", response_model=AssistEstimateOut)
async def estimate_assist(
    body: AssistIn,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> AssistEstimateOut:
    """What an action would reserve, the caps it draws on and whether it needs a
    confirmation. Claude is not called; nothing is written."""
    prepared = await _prepare(body, service, backends)
    max_usd, estimate = await _estimate(service, prepared, guard, ui.confirm_above_usd)
    blocking = estimate.blocking
    return AssistEstimateOut(
        action=prepared.action,
        model=prepared.call.model,
        estimated_usd=float(estimate.usd),
        max_usd=float(max_usd),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if blocking is None else blocking.scope,
        requires_confirmation=estimate.requires_confirmation,
        confirm_above_usd=float(estimate.confirm_above_usd),
    )


@router.post("/assist/structure-profile", response_model=StructureProfileOut, responses=PROBLEMS)
async def structure_profile(
    body: StructureProfileIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A draft's description and imported images structured into an EntityProfile by the
    art director. A proposal: applying it is `POST /entities/{id}/profile`."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    out = StructureProfileOut(
        **_run_fields(run),
        profile=run.output.profile,
        names=run.output.names,
        base_revision=run.output.base_revision,
    )
    return await idem.respond(session, 200, out)


@router.post("/assist/improve-prompt", response_model=ImprovePromptOut, responses=PROBLEMS)
async def improve_prompt(
    body: ImprovePromptIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A prompt reworded toward `goal`, mentions still bound to their entities, each change
    explained."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    out = ImprovePromptOut(
        **_run_fields(run), prompt_doc=run.output.prompt_doc, changes=run.output.changes
    )
    return await idem.respond(session, 200, out)


@router.post("/assist/suggest-tags", response_model=SuggestTagsOut, responses=PROBLEMS)
async def suggest_tags(
    body: SuggestTagsIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Tags and visible metadata of outputs, by the archivist (vision). Stored as
    suggestions (`suggested_tags`, `attrs.detected`) for the person to accept or refuse."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    await service.store_suggestions(run.output)
    out = SuggestTagsOut(
        **_run_fields(run),
        items=[
            SuggestedTagsOut(output_id=s.output_id, tags=s.tags, attrs=s.attrs) for s in run.output
        ],
    )
    return await idem.respond(session, 200, out)


@router.post("/assist/voice-brief", response_model=VoiceBriefOut, responses=PROBLEMS)
async def voice_brief(
    body: VoiceBriefIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A voice design brief (English description, sample line) from an entity's profile,
    within the voice design model's limits."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    out = VoiceBriefOut(
        **_run_fields(run), description=run.output.description, sample_text=run.output.sample_text
    )
    return await idem.respond(session, 200, out)


@router.post("/assist/voice-dialogue", response_model=VoiceDialogueOut, responses=PROBLEMS)
async def voice_dialogue(
    body: VoiceDialogueIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A short exchange between two voices, to hear them together (L2-07): lines to edit, then
    to have said. Nothing is saved."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    out = VoiceDialogueOut(
        **_run_fields(run), lines=[DialogueLineOut(speaker=s, text=t) for s, t in run.output]
    )
    return await idem.respond(session, 200, out)


@router.post("/assist/compare-identity", response_model=CompareIdentityOut, responses=PROBLEMS)
async def compare_identity(
    body: CompareIdentityIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """An image against the entity's approved references (anchors first), described aspect
    by aspect: face, silhouette, hair, clothes, style. No score: a person decides (ST-17)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    result = run.output
    out = CompareIdentityOut(
        **_run_fields(run),
        asset_id=result.asset_id,
        references=result.references,
        aspects=[IdentityAspectOut(**a.model_dump()) for a in result.aspects],
        summary=result.summary,
    )
    return await idem.respond(session, 200, out)


@router.post(
    "/assist/location-directions", response_model=LocationDirectionsOut, responses=PROBLEMS
)
async def location_directions(
    body: LocationDirectionsIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Directions for a place that really differ (architecture, composition, mood, light),
    each with its own prompt: one generation per direction (ST-20). Nothing is generated
    here; a person launches the directions they keep."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    out = LocationDirectionsOut(
        **_run_fields(run),
        directions=[
            LocationDirectionOut(axis=d.axis, title=d.title, pitch=d.pitch, prompt=d.prompt)
            for d in run.output
        ],
    )
    return await idem.respond(session, 200, out)


@router.post("/assist/style-directions", response_model=StyleDirectionsOut, responses=PROBLEMS)
async def style_directions(
    body: StyleDirectionsIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Looks for the whole universe that really differ (line, colour, light, texture), each
    drawing the same scene with its own prompt (L2-06). Nothing is generated here."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    out = StyleDirectionsOut(
        **_run_fields(run),
        directions=[
            StyleDirectionOut(axis=d.axis, title=d.title, pitch=d.pitch, prompt=d.prompt)
            for d in run.output
        ],
    )
    return await idem.respond(session, 200, out)


@router.post("/assist/style-guide", response_model=StyleGuideOut, responses=PROBLEMS)
async def style_guide(
    body: StyleGuideIn,
    session: SessionDep,
    service: AssistServiceDep,
    backends: BackendsDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """The written guide of one to three style images (vision). A proposal: the universe
    changes only when a person adopts it (`PUT /universes/{id}/style`)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    run = await _run(body, service, backends, guard, ui.confirm_above_usd)
    return await idem.respond(session, 200, StyleGuideOut(**_run_fields(run), guide=run.output))
