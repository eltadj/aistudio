"""Identity capsules: list and add references, approve, mark anchors, retire (section 16);
promote Lab outputs, correct a reference, build the capsule (steps 10 and 12, L1-08), the
candidates waiting in S16, the canon entry of a draft (step 13, L1-10), the published versions
and what the next one would change (L2-05).

Every decision is recorded in `reviews` with who took it: the person, or an agent acting
for them (`act` claim of the token), which may never mark or retire an anchor.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import (
    ActorDep,
    AssetServiceDep,
    BudgetGuardDep,
    LinterDep,
    SessionDep,
    UiConfigDep,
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
from services.api.routers.entities import get_entity
from services.api.schemas import (
    AssetOut,
    AssetScoreOut,
    CanonEntryOut,
    CanonizeIn,
    CapsuleApproveIn,
    CapsuleBuildEstimateOut,
    CapsuleBuildIn,
    CapsuleBuildOut,
    CapsuleCheckOut,
    CapsuleItemIn,
    CapsuleItemOut,
    CapsuleItemPatch,
    CapsuleRetireIn,
    CapsuleSlotOut,
    CapsuleVersionOut,
    CapsuleVersionsOut,
    CapUsageOut,
    ChangeSetOut,
    CoherenceOut,
    IdentityEstimateOut,
    IdentityIn,
    IdentityOut,
    InboxEntityOut,
    InboxReferenceOut,
    ItemScoreOut,
    LookOut,
    PromoteIn,
    PromoteManyIn,
    PromoteManyOut,
    PublishVersionIn,
    RestoredOut,
    VersionItemOut,
    WearerOut,
    WorkingCopyOut,
)
from studio_core.assets import CapsuleRole, CapsuleService, CapsuleStatus, ImageEmbedder
from studio_core.config import CapsulesConfig, EmbeddingConfig, LabPresetsConfig
from studio_core.db import models
from studio_core.ir import StoryTime
from studio_core.lab.canon_entry import CanonEntry, CanonEntryService
from studio_core.lab.capsule_build import (
    CapsuleBuild,
    CapsuleBuilder,
    PromotionService,
    identity_scores,
)
from studio_core.lab.generations import merge_attrs
from studio_core.lab.identity import IdentityService
from studio_core.lab.motion import check_motion
from studio_core.lab.versions import CapsuleVersions
from studio_core.lab.wardrobe import wardrobe

router = APIRouter(tags=["capsules"], dependencies=[Depends(require_user)])


async def item_out(session: AsyncSession, item: models.CapsuleItem) -> CapsuleItemOut:
    asset = await session.get(models.Asset, item.asset_id)
    assert asset is not None  # foreign key
    return CapsuleItemOut.of(item, asset)


@router.get("/entities/{entity_id}/capsule", response_model=Page[CapsuleItemOut])
async def list_capsule(
    entity_id: UUID,
    session: SessionDep,
    status: Annotated[list[CapsuleStatus] | None, Query()] = None,
    role: CapsuleRole | None = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[CapsuleItemOut]:
    """Oldest first; candidates and approved items unless `status` says otherwise."""
    await get_entity(session, entity_id)
    ci = models.CapsuleItem
    stmt = (
        select(ci, models.Asset)
        .join(models.Asset, models.Asset.id == ci.asset_id)
        .where(ci.entity_id == entity_id, ci.status.in_(status or ["candidate", "approved"]))
        .order_by(ci.created_at, ci.id)
    )
    if role is not None:
        stmt = stmt.where(ci.role == role)
    if (after := decode_cursor(cursor, 2)) is not None:
        created, last_id = datetime.fromisoformat(after[0]), UUID(after[1])
        stmt = stmt.where(
            or_(ci.created_at > created, and_(ci.created_at == created, ci.id > last_id))
        )
    rows = (await session.execute(stmt.limit(limit + 1))).all()
    items = [CapsuleItemOut.of(item, asset) for item, asset in rows[:limit]]
    more = len(rows) > limit
    return Page(
        items=items,
        next_cursor=encode_cursor(items[-1].created_at.isoformat(), items[-1].id) if more else None,
    )


@router.post("/entities/{entity_id}/capsule", status_code=201, response_model=CapsuleItemOut)
async def add_reference(
    entity_id: UUID,
    body: CapsuleItemIn,
    request: Request,
    session: SessionDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Add a reference as `candidate`; with `approve`, a person adds and approves it in one
    gesture (« Ajouter aux références », ST-19)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    service = CapsuleService(session)
    attrs = (
        body.attrs.model_dump(mode="json", exclude_none=True, exclude={"ir_version"})
        if body.attrs is not None
        else None
    )
    if body.role == "motion" and (asset := await session.get(models.Asset, body.asset_id)):
        check_motion(asset, _presets(request).motion)
    yaw = body.view_yaw if body.view_yaw is not None else (attrs or {}).get("view_yaw")
    existing = await service.live(entity_id, body.asset_id, body.role) if body.approve else None
    item = existing or await service.add(
        entity_id,
        body.asset_id,
        role=body.role,
        actor=actor,
        tags=body.tags,
        view_yaw=yaw,
        view_pitch=body.view_pitch,
        outfit_slug=body.outfit_slug,
        attrs=attrs,
    )
    if body.approve:
        item = await service.approve_in_place(item, actor=actor)
    return await idem.respond(session, 201, await item_out(session, item))


@router.get("/capsule-items/{item_id}", response_model=CapsuleItemOut)
async def read_item(item_id: UUID, session: SessionDep) -> CapsuleItemOut:
    return await item_out(session, await CapsuleService(session).get(item_id))


@router.post("/capsule-items/{item_id}/approve", response_model=CapsuleItemOut)
async def approve_item(
    item_id: UUID,
    body: CapsuleApproveIn,
    session: SessionDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Approve a candidate; `anchor: true` also marks it as an anchor (or an approved item)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    item = await CapsuleService(session).approve(
        item_id, actor=actor, anchor=body.anchor, note=body.note
    )
    return await idem.respond(session, 200, await item_out(session, item))


@router.post("/capsule-items/{item_id}/retire", response_model=CapsuleItemOut)
async def retire_item(
    item_id: UUID,
    body: CapsuleRetireIn,
    session: SessionDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Take a reference out of the capsule for good: reject a candidate (with its reason),
    retire an approved one (an anchor: people only)."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    item = await CapsuleService(session).retire(item_id, actor=actor, reason=body.reason)
    return await idem.respond(session, 200, await item_out(session, item))


@router.patch("/capsule-items/{item_id}", response_model=CapsuleItemOut)
async def update_item(
    item_id: UUID, body: CapsuleItemPatch, session: SessionDep, actor: ActorDep
) -> CapsuleItemOut:
    """Tags, metadata (the angle follows `attrs.view_yaw`), pitch, outfit."""
    service = CapsuleService(session)
    current = await service.get(item_id)
    attrs = merge_attrs(current.attrs or {}, body.attrs) if body.attrs is not None else None
    item = await service.update(
        item_id,
        actor=actor,
        tags=body.tags,
        attrs=attrs,
        view_pitch=body.view_pitch,
        outfit_slug=body.outfit_slug,
        clear_outfit=body.clear_outfit,
    )
    return await item_out(session, item)


def _presets(request: Request) -> LabPresetsConfig:
    presets: LabPresetsConfig = request.app.state.lab_presets
    return presets


@router.post(
    "/generation-outputs/{output_id}/promote", status_code=201, response_model=CapsuleItemOut
)
async def promote_output(
    output_id: UUID,
    body: PromoteIn,
    request: Request,
    session: SessionDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A Lab output becomes a candidate reference: its tags and metadata come along, its role
    is its sheet set's unless given. Approving it stays a separate, human decision."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    item = await PromotionService(session, _presets(request)).promote(
        output_id,
        actor=actor,
        entity_id=body.entity_id,
        role=body.role,
        attrs=body.attrs,
        outfit_slug=body.outfit_slug,
        approve=body.approve,
    )
    return await idem.respond(session, 201, await item_out(session, item))


@router.post(
    "/entities/{entity_id}/capsule/promote", status_code=201, response_model=PromoteManyOut
)
async def promote_outputs(
    entity_id: UUID,
    body: PromoteManyIn,
    request: Request,
    session: SessionDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Several sheet outputs at once, each with its set's role; all or nothing."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    await get_entity(session, entity_id)
    items = await PromotionService(session, _presets(request)).promote_many(
        entity_id, body.output_ids, actor=actor
    )
    out = PromoteManyOut(items=[await item_out(session, i) for i in items])
    return await idem.respond(session, 201, out)


def _build_out(build: CapsuleBuild) -> CapsuleBuildOut:
    return CapsuleBuildOut(
        entity_id=build.entity.id,
        version=build.manifest.version,
        complete=build.complete,
        checks=[
            CapsuleCheckOut(
                key=c.key,
                label=c.label,
                required=c.required,
                needed=c.needed,
                covered=c.covered,
                ok=c.ok,
                sheet_set=c.sheet_set,
                slots=[
                    CapsuleSlotOut(key=s.key, label=s.label, covered_by=s.covered_by)
                    for s in c.slots
                ],
            )
            for c in build.checks
        ],
        coherence=CoherenceOut(
            model=build.coherence.model,
            threshold=build.coherence.threshold,
            reference=build.coherence.reference,
            compared_with=build.coherence.compared_with,
            scores=[
                ItemScoreOut(item_id=s.item_id, identity=s.identity, below=s.below)
                for s in build.coherence.scores
            ],
        ),
        manifest=build.manifest,
        manifest_asset_id=build.manifest_asset.id,
        manifest_sha256=build.manifest_asset.sha256,
        embedded=build.embedded,
        cost_usd=float(build.cost_usd),
    )


def _builder(
    request: Request,
    session: AsyncSession,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
) -> CapsuleBuilder:
    capsules: CapsulesConfig = request.app.state.capsules_config
    embedding: EmbeddingConfig = request.app.state.embedding_config
    embedder: ImageEmbedder | None = request.app.state.embedder
    return CapsuleBuilder(
        session,
        assets=assets,
        presets=_presets(request),
        capsules=capsules,
        embedding=embedding,
        embedder=embedder,
        budget=budget,
        confirm_above_usd=ui.confirm_above_usd,
    )


@router.post("/entities/{entity_id}/capsule/build/estimate", response_model=CapsuleBuildEstimateOut)
async def estimate_build(
    entity_id: UUID,
    request: Request,
    session: SessionDep,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
) -> CapsuleBuildEstimateOut:
    """What a build would embed and reserve (nothing is written)."""
    builder = _builder(request, session, assets, budget, ui)
    pending, estimate = await builder.estimate(entity_id)
    blocking = estimate.blocking
    return CapsuleBuildEstimateOut(
        model=builder.embedder.model if builder.embedder else None,
        identity_threshold=builder.capsules.identity_threshold,
        pending=pending,
        estimated_usd=float(estimate.usd),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if blocking is None else blocking.scope,
        requires_confirmation=estimate.requires_confirmation,
        confirm_above_usd=float(estimate.confirm_above_usd),
    )


@router.post("/entities/{entity_id}/capsule/build", response_model=CapsuleBuildOut)
async def build_capsule(
    entity_id: UUID,
    body: CapsuleBuildIn,
    request: Request,
    session: SessionDep,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
) -> CapsuleBuildOut:
    """Coverage, coherence and the manifest of the next version. Embeds the references
    that have no vector yet (paid, reserved through BudgetGuard in the Lab scope)."""
    builder = _builder(request, session, assets, budget, ui)
    return _build_out(await builder.build(entity_id, confirm_usd=body.confirm_usd))


def _identity(
    request: Request,
    session: AsyncSession,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
) -> IdentityService:
    return IdentityService(
        session,
        store=assets.store,
        capsules=request.app.state.capsules_config,
        embedder=request.app.state.embedder,
        budget=budget,
        confirm_above_usd=ui.confirm_above_usd,
    )


@router.post("/entities/{entity_id}/identity/estimate", response_model=IdentityEstimateOut)
async def estimate_identity(
    entity_id: UUID,
    body: IdentityIn,
    request: Request,
    session: SessionDep,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
) -> IdentityEstimateOut:
    """What measuring these images would cost now (nothing is written)."""
    service = _identity(request, session, assets, budget, ui)
    estimate = await service.estimate(entity_id, body.asset_ids)
    blocking = estimate.blocking
    return IdentityEstimateOut(
        model=service.embedder.model if service.embedder else None,
        estimated_usd=float(estimate.usd),
        caps=[CapUsageOut.of(c) for c in estimate.caps],
        blocking=None if blocking is None else blocking.scope,
        requires_confirmation=estimate.requires_confirmation,
        confirm_above_usd=float(estimate.confirm_above_usd),
    )


@router.post("/entities/{entity_id}/identity", response_model=IdentityOut)
async def measure_identity(
    entity_id: UUID,
    body: IdentityIn,
    request: Request,
    session: SessionDep,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
) -> IdentityOut:
    """How close images are to the entity's official references. An image not measured yet
    is embedded (paid, reserved through BudgetGuard in the Lab scope), once for all."""
    check = await _identity(request, session, assets, budget, ui).compare(
        entity_id, body.asset_ids, confirm_usd=body.confirm_usd
    )
    return IdentityOut(
        model=check.model,
        threshold=check.threshold,
        reference=check.reference,
        compared_with=check.compared_with,
        scores=[
            AssetScoreOut(asset_id=s.asset_id, identity=s.identity, below=s.below)
            for s in check.scores
        ],
        cost_usd=float(check.cost_usd),
    )


def _entry_out(entity_id: UUID, entry: CanonEntry) -> CanonEntryOut:
    return CanonEntryOut(
        entity_id=entity_id,
        change_set=ChangeSetOut.of(entry.change_set),
        manifest=entry.manifest,
        manifest_asset_id=entry.manifest_asset.id if entry.manifest_asset else None,
        gaps=entry.gaps,
        wearer=None
        if entry.wearer is None or entry.wearer_version is None
        else WearerOut(
            entity_id=entry.wearer.id,
            slug=entry.wearer.slug,
            name=entry.wearer.name,
            version=entry.wearer_version,
        ),
    )


@router.get("/entities/{entity_id}/outfits", response_model=list[LookOut])
async def list_outfits(
    entity_id: UUID, session: SessionDep, assets: AssetServiceDep
) -> list[LookOut]:
    """The wardrobe of a character (L2-02): the outfits made for them, in progress or in the
    story, and since when each can be worn."""
    return [
        LookOut(
            slug=k.slug,
            name=k.name,
            entity_id=k.entity.id if k.entity else None,
            lifecycle=k.entity.lifecycle if k.entity else None,
            exploration_id=k.exploration_id,
            asset_id=k.asset_id,
            images=k.images,
            version=k.version,
            since=None if k.since is None else StoryTime.from_pos(k.since),
            worn=k.worn,
        )
        for k in await wardrobe(session, assets, entity_id)
    ]


def _versions(
    request: Request,
    session: SessionDep,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
    linter: LinterDep,
) -> CapsuleVersions:
    builder = _builder(request, session, assets, budget, ui)
    return CapsuleVersions(session, assets=assets, builder=builder, linter=linter)


VersionsDep = Annotated[CapsuleVersions, Depends(_versions)]


@router.get("/entities/{entity_id}/capsule/versions", response_model=CapsuleVersionsOut)
async def list_versions(
    entity_id: UUID, session: SessionDep, service: VersionsDep, branch: str = "main"
) -> CapsuleVersionsOut:
    """The published versions of a capsule, each with the references it holds and the story
    time it is in force from; what the approved references would change in the last one."""
    versions = await service.published(entity_id, branch=branch)
    working = await service.working(entity_id, branch=branch)
    ids = {i.asset_id for v in versions if v.manifest for i in v.manifest.items}
    ids.update(working.added)
    rows = await session.scalars(select(models.Asset).where(models.Asset.id.in_(ids)))
    found = {a.id: AssetOut.of(a) for a in rows}
    pending = await service.pending(entity_id)
    return CapsuleVersionsOut(
        versions=[
            CapsuleVersionOut(
                version=v.version,
                manifest_sha256=v.manifest_sha256,
                branch=v.branch,
                since=StoryTime.from_pos(v.story_pos),
                published_at=v.published_at,
                in_force=v.in_force,
                items=None
                if v.manifest is None
                else sorted(
                    (
                        VersionItemOut(
                            asset=found[i.asset_id],
                            role=i.role,
                            label=i.label,
                            anchor=i.asset_id in v.manifest.anchors,
                        )
                        for i in v.manifest.items
                        if i.asset_id in found
                    ),
                    key=lambda i: not i.anchor,
                ),
            )
            for v in versions
        ],
        working=WorkingCopyOut(
            changed=working.changed,
            added=[found[i] for i in working.added if i in found],
            removed=[found[i] for i in working.removed if i in found],
        ),
        pending=None if pending is None else ChangeSetOut.of(pending),
    )


@router.post("/entities/{entity_id}/capsule/versions", response_model=ChangeSetOut)
async def propose_version(
    entity_id: UUID,
    body: PublishVersionIn,
    session: SessionDep,
    service: VersionsDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Propose the approved references as the next version, in force from `at`. It waits for a
    person's approval (POST /change-sets/{id}/approve); earlier story times keep theirs."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    cs = await service.propose(entity_id, branch=body.branch, story_pos=body.at.pos, actor=actor)
    return await idem.respond(session, 200, ChangeSetOut.of(cs))


@router.post("/entities/{entity_id}/capsule/versions/{version}/restore", response_model=RestoredOut)
async def restore_version(
    entity_id: UUID,
    version: int,
    session: SessionDep,
    service: VersionsDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Put the working references back as they were in `version`. The canon does not change
    until a person publishes them as a new version."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    done = await service.restore(entity_id, version, actor=actor)
    out = RestoredOut(version=done.version, approved=done.approved, set_aside=done.set_aside)
    return await idem.respond(session, 200, out)


@router.post("/entities/{entity_id}/canonize", response_model=CanonEntryOut)
async def canonize(
    entity_id: UUID,
    body: CanonizeIn,
    request: Request,
    session: SessionDep,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
    linter: LinterDep,
    actor: ActorDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Step 13: propose the change set that brings the draft into the canon (`EntityCreated`
    on its id, its surface attributes, `CapsuleVersionPublished`). It waits for a person's
    approval (POST /change-sets/{id}/approve) whoever proposes it; the draft becomes a
    candidate. While a proposal is pending, the same one is returned."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    service = CanonEntryService(
        session,
        builder=_builder(request, session, assets, budget, ui),
        assets=assets,
        linter=linter,
    )
    entry = await service.propose(
        entity_id, branch=body.branch, story_pos=body.pos, actor=actor, wear=body.wear
    )
    return await idem.respond(session, 200, _entry_out(entity_id, entry))


@router.get("/entities/{entity_id}/canonize", response_model=CanonEntryOut | None)
async def canon_entry(
    entity_id: UUID,
    request: Request,
    session: SessionDep,
    assets: AssetServiceDep,
    budget: BudgetGuardDep,
    ui: UiConfigDep,
) -> CanonEntryOut | None:
    """The last canon-entry change set of the entity, whatever its status (null if none)."""
    service = CanonEntryService(
        session, builder=_builder(request, session, assets, budget, ui), assets=assets
    )
    latest = await service.latest(entity_id)
    return None if latest is None else _entry_out(entity_id, await service.read(latest))


async def references_out(
    session: AsyncSession,
    request: Request,
    rows: Sequence[tuple[models.CapsuleItem, models.Asset, models.Entity]],
) -> list[InboxReferenceOut]:
    """Candidate references, each beside the official ones of its entity and judged against them."""
    capsules: CapsulesConfig = request.app.state.capsules_config
    measured = request.app.state.embedder is not None
    ci = models.CapsuleItem
    anchors: dict[UUID, list[tuple[models.CapsuleItem, models.Asset]]] = {
        entity.id: [] for _, _, entity in rows
    }
    found = await session.execute(
        select(ci, models.Asset)
        .join(models.Asset, models.Asset.id == ci.asset_id)
        .where(ci.entity_id.in_(anchors), ci.status == "approved", ci.is_anchor.is_(True))
        .order_by(ci.created_at, ci.id)
    )
    for anchor, asset in found.all():
        anchors[anchor.entity_id].append((anchor, asset))
    items = []
    for item, asset, entity in rows:
        refs = [a for a, _ in anchors[entity.id] if a.embedding_model == item.embedding_model]
        scores = identity_scores([item], refs, capsules.identity_threshold)
        items.append(
            InboxReferenceOut(
                item=CapsuleItemOut.of(item, asset),
                entity=InboxEntityOut(
                    id=entity.id,
                    universe_id=entity.universe_id,
                    name=entity.name,
                    slug=entity.slug,
                    kind=entity.kind,
                    lifecycle=entity.lifecycle,
                ),
                anchors=[AssetOut.of(a) for _, a in anchors[entity.id][:3]],
                identity=scores[0].identity if scores else None,
                below=scores[0].below if scores else None,
                threshold=capsules.identity_threshold,
                measured=measured,
            )
        )
    return items


@router.get("/capsule-items", response_model=Page[InboxReferenceOut])
async def list_candidates(
    request: Request,
    session: SessionDep,
    universe_id: UUID | None = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[InboxReferenceOut]:
    """S16, Références: candidates waiting for a decision, oldest first."""
    ci, e = models.CapsuleItem, models.Entity
    stmt = (
        select(ci, models.Asset, e)
        .join(models.Asset, models.Asset.id == ci.asset_id)
        .join(e, e.id == ci.entity_id)
        .where(ci.status == "candidate", e.lifecycle != "archived")
        .order_by(ci.created_at, ci.id)
    )
    if universe_id is not None:
        stmt = stmt.where(e.universe_id == universe_id)
    if (after := decode_cursor(cursor, 2)) is not None:
        created, last_id = datetime.fromisoformat(after[0]), UUID(after[1])
        stmt = stmt.where(
            or_(ci.created_at > created, and_(ci.created_at == created, ci.id > last_id))
        )
    rows = [(r[0], r[1], r[2]) for r in (await session.execute(stmt.limit(limit + 1))).all()]
    items = await references_out(session, request, rows[:limit])
    more = len(rows) > limit
    return Page(
        items=items,
        next_cursor=(
            encode_cursor(items[-1].item.created_at.isoformat(), items[-1].item.id)
            if more
            else None
        ),
    )
