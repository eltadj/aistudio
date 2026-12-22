"""Lab generations (docs/plan.md 12 and 16, revision 2): estimate, launch, gallery feed.

A launch writes the `generations` row and its idempotent response, commits, then starts
LabGenerationWorkflow, which reserves, submits, copies the outputs and settles. Progress
reaches the interface on the SSE stream (`generation.updated`, `output.added`).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import (
    AssetServiceDep,
    BudgetGuardDep,
    GenerationRunnerDep,
    GenerationServiceDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    UserDep,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.pagination import (
    DEFAULT_LIMIT,
    CursorQuery,
    LimitQuery,
    Page,
    decode_cursor,
    encode_cursor,
)
from services.api.schemas import (
    AssetOut,
    EstimateIn,
    EstimateOut,
    GenerationDetailOut,
    GenerationIn,
    GenerationOut,
    GenerationOutputOut,
    GenerationStatus,
    LineageEdgeOut,
    LineageNodeOut,
    LineageOut,
    LineageUseOut,
    OutputPatch,
    OutputsBulkIn,
    OutputsBulkOut,
    OutputState,
)
from studio_core.assets import CapsuleRole, CapsuleStatus
from studio_core.db import models
from studio_core.errors import (
    BudgetExceeded,
    InvalidInput,
    InvalidStateTransition,
    OrchestratorUnavailable,
)
from studio_core.lab.explorations import ExplorationService
from studio_core.lab.generations import FINISHED, UNSET, FeedQuery, Priced
from studio_core.lab.lineage import LineageNode, LineageService
from studio_core.lab.orchestration import GenerationFailure
from studio_core.logging import get_logger
from studio_core.providers.budget import BudgetGuard, Estimate

router = APIRouter(tags=["generations"], dependencies=[Depends(require_user)])
log = get_logger("api.generations")


async def _estimate(guard: BudgetGuard, priced: Priced, confirm_above_usd: Decimal) -> Estimate:
    return await guard.estimate(priced.request, confirm_above_usd=confirm_above_usd, scope="lab")


async def _outputs_out(
    session: AsyncSession, outputs: Sequence[models.GenerationOutput]
) -> list[GenerationOutputOut]:
    ids = {o.asset_id for o in outputs}
    assets = (
        {
            a.id: a
            for a in await session.scalars(select(models.Asset).where(models.Asset.id.in_(ids)))
        }
        if ids
        else {}
    )
    return [GenerationOutputOut.of(o, assets[o.asset_id]) for o in outputs]


@router.post("/generations/estimate", response_model=EstimateOut)
async def estimate_generation(
    body: EstimateIn,
    service: GenerationServiceDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
) -> EstimateOut:
    """What launching `spec_draft` would cost and reserve, the caps it draws on and whether
    it needs a confirmation. Nothing is written; called (debounced) by every paid button."""
    priced = await service.price(body.spec_draft)
    return EstimateOut.of(priced, await _estimate(guard, priced, ui.confirm_above_usd))


@router.post(
    "/generations",
    status_code=202,
    response_model=GenerationOut,
    responses={409: {"description": "confirmation_required or budget_exceeded"}},
)
async def launch_generation(
    body: GenerationIn,
    session: SessionDep,
    service: GenerationServiceDep,
    runner: GenerationRunnerDep,
    guard: BudgetGuardDep,
    launcher: LauncherDep,
    user: UserDep,
    ui: UiConfigDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Launch a Lab generation (Idempotency-Key required). Above `confirm_above_usd`, the
    body must confirm at least the estimate (409 `confirmation_required`); a cap the cost
    would overshoot refuses it at once (409 `budget_exceeded`)."""
    if idem.key is None:
        raise InvalidInput("a launch needs an Idempotency-Key header", field="Idempotency-Key")
    if (replay := await idem.replay(session)) is not None:
        return replay
    explorations = ExplorationService(session, ui)
    exploration = await explorations.get(body.exploration_id, lock=True)
    priced = await service.price(body.spec_draft)
    estimate = await _estimate(guard, priced, ui.confirm_above_usd)
    estimate.check_confirmation(body.confirm_usd)
    if (cap := estimate.blocking) is not None:
        raise BudgetExceeded(
            f"{cap.scope} cap: {estimate.usd} $ asked, {cap.remaining_usd} $ left",
            scope=cap.scope,
            requested_usd=str(estimate.usd),
            remaining_usd=str(cap.remaining_usd),
        )
    generation = await service.create(
        exploration,
        priced,
        created_by=user,
        prompt_doc=body.prompt_doc,
        parent_generation_id=body.parent_generation_id,
        source_output_id=body.source_output_id,
    )
    await explorations.touch(exploration)
    response = await idem.respond(session, 202, GenerationOut.of(generation, []))
    await session.commit()  # the workflow reads the row: it must exist before the start
    try:
        await launcher.start(generation.id)
    except OrchestratorUnavailable as exc:
        # The launch did not happen: the generation shows as failed and the key is freed,
        # so retrying with it launches again.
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
        log.warning("lab.launch_failed", generation_id=str(generation.id), detail=exc.detail)
        raise
    return response


@router.get("/generations", response_model=Page[GenerationOut])
async def list_generations(
    session: SessionDep,
    service: GenerationServiceDep,
    universe_id: UUID | None = None,
    exploration_id: UUID | None = None,
    entity_id: UUID | None = None,
    media: Annotated[list[Literal["image", "video", "audio"]] | None, Query()] = None,
    state: Annotated[
        list[OutputState] | None,
        Query(description="Outputs to show (default new and kept); others are left out"),
    ] = None,
    status: Annotated[list[GenerationStatus] | None, Query()] = None,
    backend_id: Annotated[list[str] | None, Query()] = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[GenerationOut]:
    """The gallery feed: generations, most recent first, each with its outputs. Give
    `universe_id` or `exploration_id`."""
    after = decode_cursor(cursor, 2)
    items = await service.feed(
        FeedQuery(
            universe_id=universe_id,
            exploration_id=exploration_id,
            entity_id=entity_id,
            media=media or (),
            statuses=status or (),
            backend_ids=backend_id or (),
            states=state or (),
        ),
        after=(datetime.fromisoformat(after[0]), UUID(after[1])) if after else None,
        limit=limit,
    )
    page = items[:limit]
    outs = await _outputs_out(session, [o for item in page for o in item.outputs])
    by_generation: dict[UUID, list[GenerationOutputOut]] = {}
    for out in outs:
        by_generation.setdefault(out.generation_id, []).append(out)
    result = [GenerationOut.of(i.generation, by_generation.get(i.generation.id, [])) for i in page]
    last = page[-1].generation if page else None
    more = len(items) > limit and last is not None
    return Page(
        items=result,
        next_cursor=encode_cursor(last.created_at.isoformat(), last.id) if more and last else None,
    )


@router.get("/generations/{generation_id}", response_model=GenerationDetailOut)
async def get_generation(
    generation_id: UUID, session: SessionDep, service: GenerationServiceDep
) -> GenerationDetailOut:
    """The inspector: spec, exact request and its hash, cost, error, every output (rejected
    included), lineage."""
    generation = await service.get(generation_id)
    outputs = (await service.outputs([generation_id])).get(generation_id, [])
    return GenerationDetailOut.detail(
        generation, await _outputs_out(session, outputs), await service.children(generation_id)
    )


@router.post("/generations/{generation_id}/cancel", status_code=202, response_model=GenerationOut)
async def cancel_generation(
    generation_id: UUID,
    session: SessionDep,
    service: GenerationServiceDep,
    runner: GenerationRunnerDep,
    launcher: LauncherDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Cancel before submission: the reservation is released and nothing is billed. Once
    submitted the job is paid for and runs to its end (409). The final state arrives on the
    stream; a generation already cancelled is returned as is."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    generation = await service.get(generation_id)
    if generation.status in ("submitted", "running"):
        raise InvalidStateTransition(
            f"generation {generation_id} is already {generation.status}: it will finish and "
            "be billed"
        )
    if generation.status != "cancelled" and generation.status in FINISHED:
        raise InvalidStateTransition(f"generation {generation_id} is {generation.status}")
    if generation.status == "queued":
        await session.commit()
        if not await launcher.cancel(generation_id):
            await runner.finish(generation_id, "cancelled")  # no workflow: end it here
        await session.refresh(generation)
    outputs = (await service.outputs([generation_id])).get(generation_id, [])
    out = GenerationOut.of(generation, await _outputs_out(session, outputs))
    return await idem.respond(session, 202, out)


@router.patch("/generation-outputs/{output_id}", response_model=GenerationOutputOut)
async def update_output(
    output_id: UUID,
    body: OutputPatch,
    session: SessionDep,
    service: GenerationServiceDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Keep or reject (hidden, never deleted) an output; rate, tag, describe (`attrs`,
    checked by ReferenceAttrs) or annotate it. A suggested tag is accepted by moving it from
    `suggested_tags` to `tags`, refused by leaving it out of both."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    given = body.model_fields_set
    output = await service.update_output(
        output_id,
        state=body.state,
        rating=body.rating if "rating" in given else UNSET,
        tags=body.tags,
        suggested_tags=body.suggested_tags,
        attrs=body.attrs,
        note=body.note if "note" in given else UNSET,
    )
    [out] = await _outputs_out(session, [output])
    return await idem.respond(session, 200, out)


@router.get("/generation-outputs/{output_id}/lineage", response_model=LineageOut)
async def output_lineage(
    output_id: UUID, session: SessionDep, assets: AssetServiceDep
) -> LineageOut:
    """Where an output comes from (the image it edits, the references it was made with) and
    what was made from it, with the entities and capsule versions that use each media."""
    found = await LineageService(session, assets).of(output_id)
    return LineageOut(
        focus=found.focus,
        nodes=[_lineage_node(n) for n in found.nodes],
        edges=[LineageEdgeOut(source=e.source, target=e.target, kind=e.kind) for e in found.edges],
        truncated=found.truncated,
    )


def _lineage_node(node: LineageNode) -> LineageNodeOut:
    made = node.generation
    return LineageNodeOut(
        asset=AssetOut.of(node.asset),
        depth=node.depth,
        output_id=node.output.id if node.output else None,
        generation_id=made.id if made else None,
        exploration_id=made.exploration_id if made else None,
        model=made.backend_id if made else None,
        operator=made.operator if made else None,
        prompt=(made.instruction or made.spec.get("prompt")) if made else None,
        created_at=node.output.created_at if node.output else node.asset.created_at,
        used_by=[
            LineageUseOut(
                entity_id=m.entity.id,
                slug=m.entity.slug,
                name=m.entity.name,
                kind=m.entity.kind,
                role=cast(CapsuleRole, m.role),
                status=cast(CapsuleStatus, m.status),
                anchor=m.is_anchor,
                versions=m.versions,
            )
            for m in node.used_by
        ],
    )


@router.post("/generation-outputs/bulk", response_model=OutputsBulkOut)
async def update_outputs(
    body: OutputsBulkIn,
    session: SessionDep,
    service: GenerationServiceDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Grouped edit of a selection (step 9): add and remove tags, set metadata fields, keep
    or reject. All or nothing; an added tag leaves the suggestions."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    outputs = await service.update_outputs(
        body.output_ids,
        add_tags=body.add_tags,
        remove_tags=body.remove_tags,
        attrs=body.attrs,
        state=body.state,
    )
    out = OutputsBulkOut(items=await _outputs_out(session, outputs))
    return await idem.respond(session, 200, out)
