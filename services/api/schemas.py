"""Request and response bodies of the API routes (exported to the TypeScript client)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from studio_core.assets import (
    AssetKind,
    CapsuleRole,
    CapsuleStatus,
    PresignedUpload,
    UploadTicket,
)
from studio_core.costs import (
    CostReport,
    GenerationCost,
    Named,
    PriceCheck,
    Reconciliation,
    Repricing,
    Totals,
)
from studio_core.costs.service import UNIT_OF_LEDGER
from studio_core.db import models
from studio_core.ir import EntityProfile, RefRole
from studio_core.ir.base import StoryTime
from studio_core.ir.generation import ReferenceItem
from studio_core.ir.lab import (
    CapsuleManifest,
    GenerationSpec,
    Operator,
    ReferenceAttrs,
    ReferenceOverride,
    Region,
    SpecReference,
)
from studio_core.ir.prompt import PromptDoc
from studio_core.lab.autopilot import PlannedStep, RunView, StopReason
from studio_core.lab.chat import (
    AutopilotCard,
    ComparedImage,
    ComparisonCard,
    ConflictCard,
    GenerationCard,
    RedoCard,
    ScriptCard,
)
from studio_core.lab.explorations import (
    AutopilotStep,
    Brief,
    Envelope,
    ExplorationSummary,
    Mode,
)
from studio_core.lab.gallery import GalleryItem
from studio_core.lab.generations import FROM_TAKE, Priced, split_attrs
from studio_core.lab.model_choice import Choices
from studio_core.lab.orchestration import lab_autopilot_workflow_id
from studio_core.lab.sheet_checks import doubts
from studio_core.lab.sheets import SheetSetRequest
from studio_core.lab.voices import LibraryVoice, LinesKind, VoiceRef
from studio_core.ledger.changesets import ChangeSetService, ValidationReport
from studio_core.ledger.events import AnyEvent, EntityKind, Slug, StoredEvent
from studio_core.ledger.lint.rules import AnyRule
from studio_core.ledger.projections import EntityState
from studio_core.library import Facets, LibraryEntity
from studio_core.providers.base import ModelCapabilities
from studio_core.providers.budget import BudgetView, CapUsage, Estimate
from studio_core.providers.explain import explain
from studio_core.providers.params import ParamSpec
from studio_core.providers.pricing import PriceBook, PriceUnit, Rate


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ universes
class UniverseIn(_In):
    slug: Slug
    name: str = Field(min_length=1)
    bible_md: str = ""
    style: dict[str, Any] = {}


class UniverseStyleIn(_In):
    """The art direction a person adopts; what is absent stays (L2-06)."""

    anchors: list[UUID] | None = Field(
        default=None,
        max_length=3,
        description="Official style images, in order: the first follows every new Lab image",
    )
    guide: str | None = Field(default=None, max_length=4000)


class UniversePatch(_In):
    name: str | None = Field(default=None, min_length=1)
    bible_md: str | None = None
    style: dict[str, Any] | None = None


class UniverseOut(BaseModel):
    id: UUID
    slug: str
    name: str
    bible_md: str
    style: dict[str, Any]
    created_at: datetime

    @classmethod
    def of(cls, u: models.Universe) -> UniverseOut:
        return cls(
            id=u.id,
            slug=u.slug,
            name=u.name,
            bible_md=u.bible_md,
            style=u.style,
            created_at=u.created_at,
        )


# ------------------------------------------------------------------ entities
class EntityIn(_In):
    kind: EntityKind
    slug: Slug
    name: str = Field(min_length=1)
    description_short: str = ""
    core: dict[str, Any] = {}
    branch: str = "main"
    at: StoryTime = Field(
        default_factory=lambda: StoryTime.from_pos(0),
        description="Story time of the creation (default: before episode 1)",
    )


Lifecycle = Literal["draft", "candidate", "approved", "canonical", "archived"]


class DemoUniverseOut(BaseModel):
    """The demo universe after `POST /universes/demo`; `created` is false when it was there."""

    universe: UniverseOut
    created: bool


class EntityOut(BaseModel):
    id: UUID
    universe_id: UUID
    kind: str
    slug: str
    name: str
    description_short: str
    lifecycle: Lifecycle
    created_by: str = Field(description="E-mail or 'agent:<name>'; 'system' before drafts")
    tags: list[str] = Field(description="The entity's own tags")
    thumbnail_asset_id: UUID | None = Field(description="Main image chosen for the entity")
    created_at: datetime

    @classmethod
    def of(cls, e: models.Entity) -> EntityOut:
        return cls(
            id=e.id,
            universe_id=e.universe_id,
            kind=e.kind,
            slug=e.slug,
            name=e.name,
            description_short=e.description_short,
            lifecycle=cast(Lifecycle, e.lifecycle),
            created_by=e.created_by,
            tags=list(e.tags),
            thumbnail_asset_id=e.thumbnail_asset_id,
            created_at=e.created_at,
        )


# ------------------------------------------------------------------ drafts (revision 2)
class DraftIn(_In):
    kind: EntityKind
    name: str | None = Field(
        default=None, min_length=1, max_length=200, description="Default: by kind (ui.yaml)"
    )


class DraftPatch(_In):
    """A draft only. Omitted fields are kept; `thumbnail_asset_id: null` clears the image."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    slug: Slug | None = None
    tags: list[str] | None = Field(default=None, max_length=50)
    thumbnail_asset_id: UUID | None = None


class ProfileIn(_In):
    profile: EntityProfile


class ProfileRevisionOut(BaseModel):
    id: UUID
    entity_id: UUID
    revision: int
    profile: EntityProfile
    source: str = Field(description="'human:<email>' or 'agent:<name>'")
    created_at: datetime

    @classmethod
    def of(cls, row: models.EntityProfile) -> ProfileRevisionOut:
        return cls(
            id=row.id,
            entity_id=row.entity_id,
            revision=row.revision,
            profile=EntityProfile.model_validate(row.profile),
            source=row.source,
            created_at=row.created_at,
        )


class DraftOut(BaseModel):
    entity: EntityOut
    profile: ProfileRevisionOut = Field(description="Latest profile revision")


class LibraryEntityOut(EntityOut):
    """An entity as a library card (docs/plan.md 17.5, S8)."""

    thumbnail_asset_id: UUID | None = Field(
        description="Image the card draws: the main image, else the capsule's first approved one"
    )
    image_asset_id: UUID | None = Field(
        description="The full image behind the thumbnail, for the viewer"
    )
    thumbnail_width: int | None = Field(description="Size of the image it shows (its ratio)")
    thumbnail_height: int | None
    tags: list[str] = Field(description="Its own tags, then its references', most used first")
    references: int = Field(description="Approved references in the capsule")
    anchors: int
    candidates: int = Field(description="References waiting for a decision")
    capsule_version: int | None = Field(
        description="Capsule version on main, for a canonical entity (badge « Canon v1 »)"
    )

    @classmethod
    def card(cls, item: LibraryEntity) -> LibraryEntityOut:
        e, c = item.entity, item.capsule
        base = EntityOut.of(e).model_dump() | {
            "lifecycle": item.lifecycle,
            "thumbnail_asset_id": c.thumbnail_asset_id,
            "tags": list(c.tags),
        }
        return cls(
            **base,
            image_asset_id=c.image_asset_id,
            thumbnail_width=c.thumbnail_width,
            thumbnail_height=c.thumbnail_height,
            references=c.references,
            anchors=c.anchors,
            candidates=c.candidates,
            capsule_version=c.capsule_version,
        )


class TagCountOut(BaseModel):
    tag: str
    count: int


class LibraryFacetsOut(BaseModel):
    """How many entities each value would leave, the other filters applied."""

    kinds: dict[str, int]
    lifecycles: dict[str, int]
    tags: list[TagCountOut] = Field(description="Most used first")

    @classmethod
    def of(cls, facets: Facets) -> LibraryFacetsOut:
        return cls(
            kinds=facets.kinds,
            lifecycles=facets.lifecycles,
            tags=[TagCountOut(tag=t, count=n) for t, n in facets.tags],
        )


class EntityPage(BaseModel):
    items: list[LibraryEntityOut]
    next_cursor: str | None = None
    facets: LibraryFacetsOut


class GoldenRecordOut(BaseModel):
    """The entity with its projected state; `state.provenance` says which event set what."""

    entity: EntityOut
    branch: str
    state: EntityState


# ------------------------------------------------------------------ events
class EventOut(BaseModel):
    id: UUID
    seq: int
    universe_id: UUID
    branch: str
    type: str
    subject_id: UUID | None
    story_pos: int
    at: StoryTime
    event: AnyEvent
    source: dict[str, Any]
    change_set_id: UUID | None
    decided_at: datetime
    superseded_by: UUID | None

    @classmethod
    def of(cls, e: StoredEvent) -> EventOut:
        return cls(
            id=e.id,
            seq=e.seq,
            universe_id=e.universe_id,
            branch=e.branch,
            type=e.type,
            subject_id=e.subject_id,
            story_pos=e.story_pos,
            at=StoryTime.from_pos(e.story_pos),
            event=e.event,
            source=e.source,
            change_set_id=e.change_set_id,
            decided_at=e.decided_at,
            superseded_by=e.superseded_by,
        )


# ------------------------------------------------------------------ rules
class RulesIn(_In):
    yaml: str = Field(description="rules: [...] as YAML (docs/plan.md, section 8)")


class RulesOut(BaseModel):
    yaml: str
    rules: list[AnyRule]


# ------------------------------------------------------------------ change sets
ChangeSetStatus = Literal[
    "proposed", "invalid", "awaiting_approval", "approved", "applied", "rejected", "conflicted"
]


class ChangeSetIn(_In):
    universe_id: UUID
    branch: str = "main"
    base_seq: int | None = Field(default=None, ge=0)
    summary: str = Field(min_length=1)
    ops: list[dict[str, Any]] = Field(
        min_length=1,
        description="Events as {subject_id?, story_pos | at, event: {type, …}, source_ref?}; "
        "malformed ops are reported in validation.errors",
    )


class ApproveIn(_In):
    note: str | None = None


class RejectIn(_In):
    reason: str = Field(min_length=1)


class ChangeSetOut(BaseModel):
    id: UUID
    universe_id: UUID
    branch: str
    base_seq: int
    author_kind: str
    author: str
    summary: str
    ops: list[dict[str, Any]]
    status: ChangeSetStatus
    validation: ValidationReport
    created_at: datetime
    decided_at: datetime | None

    @classmethod
    def of(cls, cs: models.ChangeSet) -> ChangeSetOut:
        return cls(
            id=cs.id,
            universe_id=cs.universe_id,
            branch=cs.branch,
            base_seq=cs.base_seq,
            author_kind=cs.author_kind,
            author=cs.author,
            summary=cs.summary,
            ops=cs.ops,
            status=cs.status,
            validation=ChangeSetService.report_of(cs),
            created_at=cs.created_at,
            decided_at=cs.decided_at,
        )


class EntityCreatedOut(BaseModel):
    entity: EntityOut
    change_set: ChangeSetOut


# ------------------------------------------------------------------ assets
class UploadIn(_In):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="SHA-256 of the file, lowercase hex")
    mime: str = Field(min_length=3, max_length=255)
    bytes: int = Field(gt=0)
    kind: AssetKind | None = Field(default=None, description="Derived from mime when omitted")


class AssetOut(BaseModel):
    id: UUID
    sha256: str
    kind: AssetKind
    mime: str
    bytes: int
    width: int | None
    height: int | None
    duration_ms: int | None
    fps: float | None
    thumbnail_asset_id: UUID | None = Field(
        description="JPEG thumbnail of an image or video (an asset itself)"
    )
    meta: dict[str, Any]
    created_at: datetime

    @classmethod
    def of(cls, a: models.Asset) -> AssetOut:
        thumbnail = a.meta.get("thumbnail_asset_id")
        return cls(
            id=a.id,
            sha256=a.sha256,
            kind=a.kind,
            mime=a.mime,
            bytes=a.bytes,
            width=a.width,
            height=a.height,
            duration_ms=a.duration_ms,
            fps=float(a.fps) if a.fps is not None else None,
            thumbnail_asset_id=UUID(thumbnail) if thumbnail else None,
            meta=a.meta,
            created_at=a.created_at,
        )


class PresignedUploadOut(BaseModel):
    url: str
    method: Literal["PUT"]
    headers: dict[str, str] = Field(description="Send every one of them: they are signed")
    expires_at: datetime

    @classmethod
    def of(cls, p: PresignedUpload) -> PresignedUploadOut:
        return cls(url=p.url, method="PUT", headers=p.headers, expires_at=p.expires_at)


class UploadOut(BaseModel):
    """`deduplicated`: the file is already stored, `asset` is set and nothing is to be sent.
    Otherwise PUT the bytes with `upload`, then POST `/assets/uploads/{upload_id}/complete`."""

    deduplicated: bool
    asset: AssetOut | None
    upload_id: UUID | None
    upload: PresignedUploadOut | None

    @classmethod
    def of(cls, t: UploadTicket) -> UploadOut:
        return cls(
            deduplicated=t.deduplicated,
            asset=AssetOut.of(t.asset) if t.asset is not None else None,
            upload_id=t.upload_id,
            upload=PresignedUploadOut.of(t.upload) if t.upload is not None else None,
        )


class UploadCompletedOut(BaseModel):
    """`deduplicated`: the same bytes were already stored and that asset is returned."""

    deduplicated: bool
    asset: AssetOut


class AssetUrlOut(BaseModel):
    url: str
    expires_at: datetime


# ------------------------------------------------------------------ capsules
class CapsuleItemIn(_In):
    asset_id: UUID
    role: CapsuleRole
    tags: list[str] = Field(default_factory=list, max_length=32)
    view_yaw: int | None = Field(default=None, ge=-360, le=360, description="Degrees")
    view_pitch: int | None = Field(default=None, ge=-90, le=90, description="Degrees")
    outfit_slug: Slug | None = None
    attrs: ReferenceAttrs | None = Field(
        default=None, description="Metadata (expression, pose…); its view_yaw is the angle"
    )
    approve: bool = Field(
        default=False,
        description="Add and approve in one gesture (people only); an image already proposed "
        "in that role is approved",
    )


class CapsuleApproveIn(_In):
    anchor: bool = Field(default=False, description="Also mark it as an anchor (humans only)")
    note: str | None = None


class CapsuleRetireIn(_In):
    reason: str = Field(min_length=1)


class TakeOriginOut(BaseModel):
    """The shot of an episode a reference comes from (M8-05)."""

    episode_id: UUID
    episode_number: int
    shot_id: UUID
    shot: str
    take_id: UUID
    clip_id: UUID
    at_s: float


class CapsuleItemOut(BaseModel):
    id: UUID
    entity_id: UUID
    role: CapsuleRole
    status: CapsuleStatus
    is_anchor: bool
    tags: list[str]
    view_yaw: int | None
    view_pitch: int | None
    outfit_slug: str | None
    embedding_model: str | None
    attrs: ReferenceAttrs = Field(description="Metadata (angle, expression, pose, preset)")
    source_output_id: UUID | None = Field(description="The Lab output it was promoted from")
    from_take: TakeOriginOut | None = Field(description="The clip of an episode it was read in")
    approved_at: datetime | None
    created_at: datetime
    asset: AssetOut

    @classmethod
    def of(cls, item: models.CapsuleItem, asset: models.Asset) -> CapsuleItemOut:
        known, _ = split_attrs(item.attrs or {})
        origin = (item.attrs or {}).get(FROM_TAKE)
        return cls(
            id=item.id,
            entity_id=item.entity_id,
            role=item.role,
            status=item.status,
            is_anchor=item.is_anchor,
            tags=list(item.tags),
            view_yaw=item.view_yaw,
            view_pitch=item.view_pitch,
            outfit_slug=item.outfit_slug,
            embedding_model=item.embedding_model,
            attrs=known,
            source_output_id=item.source_output_id,
            from_take=TakeOriginOut.model_validate(origin) if origin else None,
            approved_at=item.approved_at,
            created_at=item.created_at,
            asset=AssetOut.of(asset),
        )


class CapsuleItemPatch(_In):
    """Step 10: correct a reference before or after approving it."""

    tags: list[str] | None = Field(default=None, max_length=32)
    attrs: ReferenceAttrs | None = Field(
        default=None, description="Only the fields given change; a null clears that field"
    )
    view_pitch: int | None = Field(default=None, ge=-90, le=90)
    outfit_slug: Slug | None = Field(default=None, description="null with clear_outfit: none")
    clear_outfit: bool = False


class PromoteIn(_In):
    """A Lab output becomes a candidate reference (step 10)."""

    entity_id: UUID | None = Field(default=None, description="Default: the exploration's entity")
    role: CapsuleRole | None = Field(default=None, description="Default: its sheet set's role")
    attrs: ReferenceAttrs | None = Field(default=None, description="Corrections to its attrs")
    outfit_slug: Slug | None = None
    approve: bool = Field(
        default=False,
        description="Add and approve in one gesture (people only); an image already proposed "
        "in that role is approved",
    )


class PromoteManyIn(_In):
    output_ids: list[UUID] = Field(min_length=1, max_length=50)


class PromoteManyOut(BaseModel):
    items: list[CapsuleItemOut]


class CapsuleBuildIn(_In):
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the estimate, above confirm_above_usd"
    )


class CapsuleBuildEstimateOut(BaseModel):
    """What a build would reserve: the references it would embed, against the Lab caps."""

    model: str | None = Field(description="Embedder; null when none is configured")
    identity_threshold: float = Field(
        description="Under this identity score, a reference is flagged"
    )
    pending: int = Field(description="Image references without a vector of this model")
    estimated_usd: float
    caps: list[CapUsageOut]
    blocking: Literal["episode", "lab", "daily"] | None
    requires_confirmation: bool = Field(description="A build must send confirm_usd ≥ the cost")
    confirm_above_usd: float


class CapsuleSlotOut(BaseModel):
    key: str
    label: str
    covered_by: UUID | None = Field(description="The approved reference covering the cell")


class CapsuleCheckOut(BaseModel):
    key: str
    label: str
    required: bool
    needed: int
    covered: int
    ok: bool
    sheet_set: str | None = Field(description="Sheet set whose missing cells can be generated")
    slots: list[CapsuleSlotOut]


class ItemScoreOut(BaseModel):
    item_id: UUID
    identity: float = Field(description="Cosine similarity to the anchors' centroid")
    below: bool = Field(description="Under identity_threshold: flagged")


class CoherenceOut(BaseModel):
    model: str | None = Field(description="Embedder; null when none is configured: no score")
    threshold: float
    reference: Literal["anchors", "candidate_anchors"] | None
    compared_with: list[UUID] = Field(
        description="The capsule items measured against (or that would be, without embedder)"
    )
    scores: list[ItemScoreOut]


class CapsuleBuildOut(BaseModel):
    """Step 12: the checklist, the coherence report, and the manifest of the next version
    (approved items only; a content-addressed preview, not canon)."""

    entity_id: UUID
    version: int
    complete: bool = Field(description="Every required line of the checklist is met")
    checks: list[CapsuleCheckOut]
    coherence: CoherenceOut
    manifest: CapsuleManifest
    manifest_asset_id: UUID
    manifest_sha256: str
    embedded: int = Field(description="References embedded by this call")
    cost_usd: float = Field(description="What embedding them cost (cost_ledger, Lab scope)")


class IdentityIn(_In):
    asset_ids: list[UUID] = Field(min_length=1, max_length=8, description="Images to measure")
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the estimate, above confirm_above_usd"
    )


class IdentityEstimateOut(BaseModel):
    """What measuring these images would reserve (nothing for those already measured)."""

    model: str | None = Field(description="Embedder; null when none is configured: no score")
    estimated_usd: float
    caps: list[CapUsageOut]
    blocking: Literal["episode", "lab", "daily"] | None
    requires_confirmation: bool
    confirm_above_usd: float


class AssetScoreOut(BaseModel):
    asset_id: UUID
    identity: float = Field(description="Cosine similarity to the references' centroid")
    below: bool = Field(description="Under identity_threshold: flagged")


class IdentityOut(BaseModel):
    """How close images are to an entity's official references (L2-04)."""

    model: str | None = Field(description="Embedder; null when none is configured: no score")
    threshold: float
    reference: Literal["anchors", "approved"] | None = Field(
        description="What they are compared with; null when the entity has no reference yet"
    )
    compared_with: list[UUID] = Field(description="The assets measured against")
    scores: list[AssetScoreOut]
    cost_usd: float


class InboxEntityOut(BaseModel):
    id: UUID
    universe_id: UUID
    name: str
    slug: str
    kind: str
    lifecycle: str


class InboxReferenceOut(BaseModel):
    """S16, Références: a candidate with its entity, the anchors it is judged against, and
    its identity score when both are embedded (no embedding call here)."""

    item: CapsuleItemOut
    entity: InboxEntityOut
    anchors: list[AssetOut]
    identity: float | None
    below: bool | None
    threshold: float = Field(description="identity_threshold (config/capsules.yaml)")
    measured: bool = Field(description="An embedder is configured: without one, no score at all")


# ------------------------------------------------------------------ budget (M3-10)
class CapUsageOut(BaseModel):
    scope: Literal["episode", "lab", "daily", "envelope"]
    cap_usd: float
    spent_usd: float = Field(description="Settled (today, for a daily cap)")
    reserved_usd: float = Field(description="Reserved by calls still running")
    remaining_usd: float

    @classmethod
    def of(cls, cap: CapUsage) -> CapUsageOut:
        return cls(
            scope=cap.scope,
            cap_usd=float(cap.cap_usd),
            spent_usd=float(cap.spent_usd),
            reserved_usd=float(cap.reserved_usd),
            remaining_usd=float(cap.remaining_usd),
        )


class BudgetOut(BaseModel):
    day_start: datetime = Field(description="Start of the day the daily caps count from")
    lab: CapUsageOut = Field(description="Creative Lab generations today")
    daily: CapUsageOut = Field(description="Every paid call today, all scopes together")
    episode: CapUsageOut | None = Field(description="The episode's budget, when one is named")
    confirm_above_usd: float = Field(
        description="A paid action estimated above this needs an explicit confirmation"
    )

    @classmethod
    def of(cls, view: BudgetView, confirm_above_usd: Decimal) -> BudgetOut:
        return cls(
            day_start=view.day_start,
            lab=CapUsageOut.of(view.lab),
            daily=CapUsageOut.of(view.daily),
            episode=CapUsageOut.of(view.episode) if view.episode is not None else None,
            confirm_above_usd=float(confirm_above_usd),
        )


# ------------------------------------------------------------------ model catalog (M3-11)
class ParamOut(BaseModel):
    name: str
    type: Literal["int", "number", "enum", "bool", "text"]
    label: str
    default: int | float | str | bool | None
    min: float | None
    max: float | None
    values: list[str] | None
    value_labels: dict[str, str] | None = Field(description="What the screen shows for a value")
    max_length: int | None
    help: str | None
    operators: list[str] | None = Field(description="Operators it applies to; null: all")

    @classmethod
    def of(cls, name: str, spec: ParamSpec) -> ParamOut:
        return cls(name=name, **spec.model_dump())


class LimitsOut(BaseModel):
    max_ref_images: int
    max_ref_videos: int
    max_ref_audios: int
    max_outputs: int
    duration_s: dict[str, int] | None = Field(description="{min, max} of a video model")
    ratios: list[str]
    image_sizes: dict[str, int] | None = Field(
        description="{multiple, min_pixels, max_pixels} of an image model"
    )
    resolution: str | None
    fps: int | None


class CostFormulaOut(BaseModel):
    unit: Literal["second", "image", "1k_chars"]
    usd_per_unit: float


class PriceRateOut(BaseModel):
    """Where a price comes from (config/pricing.yaml, ST-12)."""

    kind: Literal["list", "promotion", "unconfirmed"] = Field(
        description="unconfirmed: no provider has published this price"
    )
    billed_per: PriceUnit
    source: str
    checked: date | None = Field(description="When the price was read at its source")
    until: date | None = Field(description="Last day of a promotion")
    note: str

    @classmethod
    def of(cls, rate: Rate | None, unit: str) -> PriceRateOut | None:
        if rate is None:
            return None
        return cls(
            kind=rate.kind,
            billed_per=unit,
            source=rate.source,
            checked=rate.checked,
            until=rate.until,
            note=rate.note,
        )


class ModelOut(BaseModel):
    backend_id: str
    kind: Literal["video", "image", "voice"]
    model: str | None
    label: str | None = Field(description="The model's name in the picker; none: show `model`")
    about: str | None = Field(description="What it is good at, in a few words")
    fake: bool = Field(description="A test back end: free, listed outside production only")
    operators: list[str]
    params: list[ParamOut] = Field(description="What the model picker offers, in order")
    limits: LimitsOut
    supports: dict[str, bool]
    cost: CostFormulaOut
    price: PriceRateOut | None = Field(description="Where the price comes from; none for a fake")
    output_retention_days: int | None

    @classmethod
    def of(cls, caps: ModelCapabilities, prices: PriceBook | None = None) -> ModelOut:
        return cls(
            backend_id=caps.backend_id,
            kind=caps.kind,
            model=caps.model,
            label=caps.label,
            about=caps.about,
            fake=caps.is_fake,
            operators=caps.operators,
            params=[ParamOut.of(name, spec) for name, spec in caps.params.items()],
            limits=LimitsOut(
                max_ref_images=caps.max_ref_images,
                max_ref_videos=caps.max_ref_videos,
                max_ref_audios=caps.max_ref_audios,
                max_outputs=caps.max_outputs,
                duration_s=caps.duration_s.model_dump() if caps.duration_s else None,
                ratios=list(caps.ratios),
                image_sizes=caps.image_sizes.model_dump() if caps.image_sizes else None,
                resolution=caps.resolution,
                fps=caps.fps,
            ),
            supports=caps.supports.model_dump(by_alias=True),
            cost=CostFormulaOut(**caps.cost.model_dump()),
            price=(
                PriceRateOut.of(prices.rate(caps.backend_id), prices.get(caps.backend_id).unit)
                if prices is not None and caps.backend_id in prices
                else None
            ),
            output_retention_days=caps.output_retention_days,
        )


class ImageModelIn(_In):
    backend_id: str = Field(min_length=1)
    params: dict[str, str | int | float | bool] = Field(
        default={},
        description="How it works: its quality, resolution, thinking. What is left out stays",
    )


class ImageModelOut(BaseModel):
    """The model that makes images from now on, in the whole studio (ADR 0021)."""

    backend_id: str | None = Field(description="null: no image model can run here")
    params: dict[str, dict[str, str | int | float | bool]] = Field(
        description="The settings each model keeps, by back end"
    )

    @classmethod
    def of(cls, choices: Choices) -> ImageModelOut:
        return cls(
            backend_id=choices.current.backend_id if choices.current else None,
            params={c.backend_id: dict(c.manner) for c in choices.every},
        )


class VideoModelIn(_In):
    backend_id: str | None = Field(
        min_length=1, description="null: the studio chooses again (« Au choix du studio »)"
    )
    params: dict[str, str | int | float | bool] = Field(
        default={}, description="How it works: its definition… What is left out stays"
    )


class VideoModelOut(BaseModel):
    """The model that films from now on, in the whole studio (ADR 0024)."""

    backend_id: str | None = Field(
        description="In force in the Lab, whoever chose it; null: no video model can run here"
    )
    chosen: bool = Field(
        description="By a person: it films the clips of episodes too. Else each clip goes to the "
        "model the trials recommend"
    )
    params: dict[str, dict[str, str | int | float | bool]] = Field(
        description="The settings each model keeps, by back end"
    )

    @classmethod
    def of(cls, choices: Choices) -> VideoModelOut:
        return cls(
            backend_id=choices.current.backend_id if choices.current else None,
            chosen=choices.chosen is not None,
            params={c.backend_id: dict(c.manner) for c in choices.every},
        )


# ------------------------------------------------------------------ Creative Lab (L1-03)
ExplorationKind = Literal[
    "character", "location", "prop", "outfit", "voice", "scene", "style", "free"
]
ExplorationStatus = Literal["active", "archived"]
GenerationStatus = Literal[
    "queued", "submitted", "running", "completed", "failed", "cancelled", "budget_blocked"
]
OutputState = Literal["new", "kept", "rejected"]


class ExplorationIn(_In):
    kind: ExplorationKind
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Default: the entity's name, else a title by kind (ui.yaml)",
    )
    entity_id: UUID | None = Field(
        default=None,
        description="An existing entity to work on. Without it, a character, location, prop "
        "or outfit exploration creates its draft entity",
    )
    mode: Mode | None = Field(default=None, description="Default: copilot")
    brief: Brief | None = None


class ExplorationPatch(_In):
    """Omitted fields are kept; `envelope: null` removes the Autopilot limits."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    mode: Mode | None = None
    brief: Brief | None = None
    envelope: Envelope | None = None
    pinned_refs: list[ReferenceItem] | None = Field(default=None, max_length=20)
    status: ExplorationStatus | None = Field(
        default=None, description="archived hides it; active brings it back"
    )
    step: int | None = Field(
        default=None, ge=1, le=14, description="Guided journey step to reopen (S5, 17.7)"
    )


class ShotPlaceOut(BaseModel):
    """A shot of an episode, and where it is."""

    id: UUID
    key: str = Field(description="ep14.sh04")
    episode_id: UUID


class ExplorationOut(BaseModel):
    id: UUID
    universe_id: UUID
    kind: ExplorationKind
    title: str
    entity_id: UUID | None = Field(description="The entity worked on (draft or canonical)")
    brief: Brief
    pinned_refs: list[ReferenceItem]
    mode: Mode
    envelope: Envelope | None
    status: ExplorationStatus
    step: int | None = Field(description="Guided journey step to reopen (S5); null outside it")
    generations: int = Field(description="Generations launched from it")
    cost_usd: float = Field(description="What they cost, settled")
    cover_asset_id: UUID | None = Field(
        description="The picture to show: latest kept output, else the latest not rejected; "
        "a video's poster; null for sounds"
    )
    concept_asset_id: UUID | None = Field(
        description="The entity's main image: the concept chosen in the journey (step 6)"
    )
    shot: ShotPlaceOut | None = Field(description="The shot it was opened from")
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, summary: ExplorationSummary) -> ExplorationOut:
        e = summary.exploration
        return cls(
            id=e.id,
            universe_id=e.universe_id,
            kind=cast(ExplorationKind, e.kind),
            title=e.title,
            entity_id=e.entity_id,
            brief=Brief.model_validate(e.brief),
            pinned_refs=[ReferenceItem.model_validate(r) for r in e.pinned_refs],
            mode=cast(Mode, e.mode),
            envelope=Envelope.model_validate(e.envelope) if e.envelope else None,
            status=cast(ExplorationStatus, e.status),
            step=e.step,
            generations=summary.generations,
            cost_usd=float(summary.cost_usd),
            cover_asset_id=summary.cover_asset_id,
            concept_asset_id=summary.concept_asset_id,
            shot=ShotPlaceOut(id=s.id, key=s.key, episode_id=s.episode_id)
            if (s := summary.shot)
            else None,
            created_at=e.created_at,
            updated_at=e.updated_at,
        )


# ------------------------------------------------------------------ Autopilot (L2-09)
AutopilotStatus = Literal["running", "paused", "stopped", "completed", "cancelled"]


class PlannedStepOut(BaseModel):
    """A step of the envelope box, before the start."""

    key: AutopilotStep
    needed: bool = Field(description="False: this journey already has it")
    actions: int = Field(description="Paid actions: calls to Claude and generations")
    usd: float

    @classmethod
    def of(cls, step: PlannedStep) -> PlannedStepOut:
        return cls(key=step.key, needed=step.needed, actions=step.actions, usd=float(step.usd))


class AutopilotEstimateOut(BaseModel):
    steps: list[PlannedStepOut]
    usd: float = Field(description="All of them")
    suggested_budget_usd: float
    max_steps: int
    stop_at: float = Field(description="Share of the budget that stops a run")


class AutopilotContinueIn(_In):
    budget_usd: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=4)
    max_steps: int | None = Field(default=None, ge=1, le=200)
    instruction: str | None = Field(
        default=None, max_length=1000, description="Joins the words of the next images; '' drops it"
    )


class AutopilotStepOut(BaseModel):
    key: AutopilotStep
    status: Literal["planned", "running", "done", "skipped"]
    estimated_usd: float = Field(description="As priced at the start")
    cost_usd: float = Field(description="Settled so far")
    actions: int
    note: str = Field(description="What Claude says of its choice")
    generation_ids: list[UUID]


class AutopilotStopOut(BaseModel):
    reason: StopReason
    step: str
    title: str = Field(description="What happened, in the creator's words")
    detail: str = Field(description="What to do now")
    output_ids: list[UUID] = Field(description="Images to look at")
    at: datetime


class AutopilotRunOut(BaseModel):
    id: UUID
    workflow_id: str
    universe_id: UUID
    exploration_id: UUID
    exploration_title: str
    status: AutopilotStatus
    envelope: Envelope
    steps: list[AutopilotStepOut]
    stop: AutopilotStopOut | None
    ready: bool = Field(description="Stopped, and what it waited for is done: it can continue")
    instruction: str
    actions: int
    budget: CapUsageOut
    created_at: datetime
    updated_at: datetime
    ended_at: datetime | None

    @classmethod
    def of(cls, view: RunView) -> AutopilotRunOut:
        run = view.run
        return cls(
            id=run.id,
            workflow_id=lab_autopilot_workflow_id(run.id),
            universe_id=run.universe_id,
            exploration_id=run.exploration_id,
            exploration_title=view.title,
            status=cast(AutopilotStatus, run.status),
            envelope=Envelope.model_validate(run.envelope),
            steps=[
                AutopilotStepOut(
                    key=s["key"],
                    status=s["status"],
                    estimated_usd=float(s["estimated_usd"]),
                    cost_usd=float(view.step_usd[s["key"]]),
                    actions=s["actions"],
                    note=s["note"],
                    generation_ids=s["generation_ids"],
                )
                for s in run.steps
            ],
            stop=AutopilotStopOut.model_validate(run.stop) if run.stop else None,
            ready=view.ready,
            instruction=run.instruction,
            actions=sum(int(s["actions"]) for s in run.steps),
            budget=CapUsageOut.of(view.usage),
            created_at=run.created_at,
            updated_at=run.updated_at,
            ended_at=run.ended_at,
        )


class AutopilotRunsOut(BaseModel):
    items: list[AutopilotRunOut]


class WorkflowSignalIn(_In):
    signal: Literal[
        "pause", "resume", "cancel", "amend", "set_mode", "replace_reference", "regenerate"
    ]
    instruction: str | None = Field(
        default=None, max_length=1000, description="For amend, and for regenerate if any"
    )
    mode: Mode | None = Field(default=None, description="For set_mode")
    unit_id: UUID | None = Field(default=None, description="For replace_reference: the clip")
    overrides: list[ReferenceOverride] = Field(
        default=[], max_length=50, description="For replace_reference: all the person's changes"
    )
    shots: list[UUID] = Field(
        default=[], max_length=60, description="For regenerate: the shots whose clips are redone"
    )
    confirm_usd: float | None = Field(
        default=None, ge=0, description="For regenerate, above confirm_above_usd"
    )


class WorkflowOut(BaseModel):
    id: str
    running: bool
    paused: bool
    signals: list[str] = Field(description="What it answers to now")


class EstimateIn(_In):
    spec_draft: GenerationSpec


class DeliveredReferenceOut(BaseModel):
    tag: str = Field(description="@Image1, @Video1… as the provider text names it")
    asset_id: UUID
    sha256: str
    fields: list[str] = Field(
        description="Where its URL goes in the request (`reference_image_urls[0]`); "
        "empty: the model would not receive it"
    )


class DeliveryOut(BaseModel):
    """What the request a launch would send does with each reference (ST-16)."""

    endpoint: str | None = Field(description="The provider endpoint, when the back end routes")
    references: list[DeliveredReferenceOut]


class EstimateOut(BaseModel):
    backend_id: str
    estimated_usd: float = Field(description="The amount a launch would reserve")
    units: float = Field(description="What the call is billed on")
    unit: str = Field(
        description="seconds, images or characters; video_seconds: sent and produced alike"
    )
    usd_per_unit: float = Field(description="Price per second, image or 1,000 characters")
    price: PriceRateOut | None = Field(description="Where the price comes from; none for a fake")
    caps: list[CapUsageOut] = Field(description="The caps the launch draws on, as they are now")
    blocking: Literal["episode", "lab", "daily"] | None = Field(
        description="The first cap this cost would overshoot: a launch would be blocked"
    )
    requires_confirmation: bool = Field(
        description="A launch must send confirm_usd ≥ estimated_usd"
    )
    confirm_above_usd: float
    delivery: DeliveryOut | None = Field(
        default=None, description="Where each reference goes in the request (ST-16)"
    )

    @classmethod
    def of(cls, priced: Priced, estimate: Estimate) -> EstimateOut:
        blocking = estimate.blocking
        sent = priced.delivery()
        return cls(
            backend_id=priced.spec.backend_id,
            estimated_usd=float(estimate.usd),
            units=float(priced.units),
            unit=priced.unit,
            usd_per_unit=priced.usd_per_unit,
            price=PriceRateOut.of(priced.rate, priced.price_unit or priced.caps.cost.unit),
            caps=[CapUsageOut.of(c) for c in estimate.caps],
            blocking=None if blocking is None else blocking.scope,
            requires_confirmation=estimate.requires_confirmation,
            confirm_above_usd=float(estimate.confirm_above_usd),
            delivery=None
            if sent is None
            else DeliveryOut(
                endpoint=sent.endpoint,
                references=[
                    DeliveredReferenceOut(
                        tag=r.tag, asset_id=r.asset_id, sha256=r.sha256, fields=r.fields
                    )
                    for r in sent.references
                ],
            ),
        )


class GenerationIn(_In):
    exploration_id: UUID = Field(description="The exploration it belongs to")
    spec_draft: GenerationSpec
    prompt_doc: PromptDoc | None = Field(
        default=None, description="The prompt as written, mentions bound to entities"
    )
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the estimate, above confirm_above_usd"
    )
    parent_generation_id: UUID | None = Field(
        default=None, description="Variation, edit or continuation of this generation"
    )
    source_output_id: UUID | None = Field(
        default=None, description="The output edited or continued (spec_draft.source_asset_id)"
    )


class GenerationErrorOut(BaseModel):
    code: str = Field(description="content_policy, timeout, budget_exceeded, invalid…")
    message: str = Field(description="The technical message, as the provider or the check said it")
    retryable: bool
    title: str | None = Field(default=None, description="What went wrong, in French (ST-10)")
    hint: str | None = Field(default=None, description="What to try, in French")

    @model_validator(mode="after")
    def _explained(self) -> GenerationErrorOut:
        """Failures stored before ST-10 are explained when read."""
        if self.title is None and (explained := explain(self.message)):
            self.title, self.hint = explained.title, explained.hint
        return self


class CompositionOut(BaseModel):
    """What the studio read in a sheet image before a person gives it a cell (ADR 0008)."""

    columns: int = Field(description="Separate subjects across")
    rows: int = Field(description="Separate subjects down")
    suspect: Literal["grid", "several"] | None
    duplicate_of: UUID | None = Field(description="An earlier image of the sheet it nearly copies")

    @classmethod
    def of(cls, found: dict[str, Any]) -> CompositionOut:
        suspect, copied = doubts(found)
        return cls(
            columns=found["columns"],
            rows=found["rows"],
            suspect=suspect,
            duplicate_of=None if copied is None else UUID(copied),
        )


class GenerationOutputOut(BaseModel):
    id: UUID
    generation_id: UUID
    index: int
    asset: AssetOut
    state: OutputState
    rating: int | None
    tags: list[str]
    suggested_tags: list[str] = Field(description="The archivist's, to accept or refuse")
    attrs: ReferenceAttrs = Field(
        description="Known by construction (the sheet's preset), then corrected by a person"
    )
    detected_attrs: ReferenceAttrs | None = Field(description="What the archivist saw")
    composition: CompositionOut | None = Field(description="Sheet images only, once read")
    note: str | None
    created_at: datetime

    @classmethod
    def of(cls, o: models.GenerationOutput, asset: models.Asset) -> GenerationOutputOut:
        known, detected = split_attrs(o.attrs)
        found = (o.scores or {}).get("composition")
        return cls(
            id=o.id,
            generation_id=o.generation_id,
            index=o.index,
            asset=AssetOut.of(asset),
            state=cast(OutputState, o.state),
            rating=o.rating,
            tags=list(o.tags),
            suggested_tags=list(o.suggested_tags),
            attrs=known,
            detected_attrs=detected,
            composition=CompositionOut.of(found) if found else None,
            note=o.note,
            created_at=o.created_at,
        )


GalleryUse = Literal["free", "proposed", "reference"]


class GalleryItemOut(BaseModel):
    """One output of the universe's gallery (S11), with where it comes from."""

    output: GenerationOutputOut
    media: Literal["image", "video", "audio"]
    prompt: str = Field(description="What was asked: the words sent, or the change asked for")
    backend_id: str
    exploration_id: UUID | None
    exploration_title: str | None
    episode_id: UUID | None = Field(description="The episode it was made for, if not in the Lab")
    entity_id: UUID | None = Field(description="The entity its exploration makes")
    entity_ids: list[UUID] = Field(description="Every entity it is about, mentions included")
    use: GalleryUse = Field(description="reference: approved in a capsule; proposed: a candidate")
    cost_usd: float = Field(description="Its share of what the generation cost")
    likeness: float | None = Field(description="« Plus comme celle-ci », by image: cosine")

    @classmethod
    def of(cls, item: GalleryItem, output: GenerationOutputOut) -> GalleryItemOut:
        g, e = item.generation, item.exploration
        return cls(
            output=output,
            media=cast(Any, g.media),
            prompt=g.instruction or str(g.spec.get("prompt") or ""),
            backend_id=g.backend_id,
            exploration_id=g.exploration_id,
            exploration_title=None if e is None else e.title,
            episode_id=g.episode_id,
            entity_id=None if e is None else e.entity_id,
            entity_ids=list(item.entity_ids),
            use=item.use,
            cost_usd=float(item.cost_usd),
            likeness=item.likeness,
        )


class GalleryModelOut(BaseModel):
    backend_id: str
    count: int


class GalleryPageOut(BaseModel):
    items: list[GalleryItemOut]
    next_cursor: str | None = None
    total: int | None = Field(description="How many match; on the first page only")
    models: list[GalleryModelOut] | None = Field(
        description="Models that made something here, whatever the filters; first page only"
    )


class SimilarIn(_In):
    output_id: UUID
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the estimate, above confirm_above_usd"
    )


class SimilarEstimateOut(BaseModel):
    method: Literal["image", "words"] = Field(
        description="image: by their vectors; words: who is in it and what was asked (free)"
    )
    source: GalleryItemOut = Field(description="The output the others are compared with")
    to_read: int = Field(description="Images never read yet: embedded once, then free")
    estimated_usd: float
    caps: list[CapUsageOut]
    blocking: Literal["episode", "lab", "daily", "envelope"] | None
    requires_confirmation: bool


class SimilarOut(BaseModel):
    method: Literal["image", "words"]
    items: list[GalleryItemOut] = Field(description="Closest first, without the output itself")
    cost_usd: float


class GalleryFilters(_In):
    """What the gallery is asked for, as its URL says it."""

    entity: list[UUID] = Field(default=[], max_length=10)
    media: list[Literal["image", "video", "audio"]] = Field(default=[], max_length=3)
    state: Literal["all", "new", "kept", "rejected"] = "all"
    model: list[str] = Field(default=[], max_length=20)
    use: GalleryUse | None = None
    cost_min: float | None = Field(default=None, ge=0)
    cost_max: float | None = Field(default=None, ge=0)
    period: Literal["today", "week", "month"] | None = None
    since: date | None = None
    until: date | None = Field(default=None, description="Included")
    q: str = Field(default="", max_length=200)


class SavedFilterIn(_In):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    filters: GalleryFilters


class SavedFilterOut(BaseModel):
    id: UUID
    name: str
    filters: GalleryFilters

    @classmethod
    def of(cls, row: models.SavedFilter) -> SavedFilterOut:
        return cls(id=row.id, name=row.name, filters=GalleryFilters.model_validate(row.filters))


class SavedFiltersOut(BaseModel):
    items: list[SavedFilterOut]


class SheetCellOut(BaseModel):
    key: str
    label: str = Field(description="Shown in the interface (French)")
    attrs: ReferenceAttrs = Field(description="Given to the output of the same rank")


class GenerationSheetOut(BaseModel):
    sheet_id: UUID
    set: str
    label: str
    cells: list[SheetCellOut]
    rank: int = Field(default=0, description="Order of the generation within its launch")
    concept_asset_id: UUID | None = Field(
        default=None, description="The concept it started from (null before 2026-12-22)"
    )
    group_id: UUID | None = Field(
        default=None, description="Spoken lines: the comparison or the dialogue they belong to"
    )
    voice: VoiceRef | None = Field(
        default=None, description="Spoken lines: the voice asked, to say the line again"
    )


class GenerationOut(BaseModel):
    id: UUID
    universe_id: UUID
    exploration_id: UUID | None
    episode_id: UUID | None = Field(description="Made for an episode, not in the Lab")
    media: Literal["image", "video", "audio"]
    operator: str
    backend_id: str
    model: str
    status: GenerationStatus
    attempts: int
    prompt: str = Field(description="Final prompt sent, @ImageN tags placed")
    prompt_doc: PromptDoc | None
    n_outputs: int = Field(description="Outputs asked for")
    params: dict[str, Any] = Field(
        description="The model's parameters of the spec (size of an image, duration and ratio "
        "of a video…), to draw the outputs still awaited at their ratio"
    )
    estimated_usd: float
    cost_usd: float = Field(description="Settled; 0 until completed")
    error: GenerationErrorOut | None
    parent_generation_id: UUID | None
    source_output_id: UUID | None
    mode: Mode
    sheet: GenerationSheetOut | None = Field(
        description="The character sheet set it makes: cell i labels output i"
    )
    created_by: str
    created_at: datetime
    submitted_at: datetime | None
    finished_at: datetime | None
    outputs: list[GenerationOutputOut] = Field(
        description="Outputs copied to our store, by index (rejected ones hidden by default)"
    )

    @classmethod
    def fields_of(cls, g: models.Generation, outputs: list[GenerationOutputOut]) -> dict[str, Any]:
        spec = GenerationSpec.model_validate(g.spec)
        return {
            "id": g.id,
            "universe_id": g.universe_id,
            "exploration_id": g.exploration_id,
            "episode_id": g.episode_id,
            "media": spec.media,
            "operator": g.operator,
            "backend_id": g.backend_id,
            "model": g.model,
            "status": g.status,
            "attempts": g.attempts,
            "prompt": spec.prompt,
            "prompt_doc": PromptDoc.model_validate(g.prompt_doc) if g.prompt_doc else None,
            "n_outputs": spec.n_outputs,
            "params": dict(spec.params),
            "estimated_usd": float(g.estimated_usd),
            "cost_usd": float(g.cost_usd),
            "error": GenerationErrorOut.model_validate(g.error) if g.error else None,
            "parent_generation_id": g.parent_generation_id,
            "source_output_id": g.source_output_id,
            "mode": g.mode,
            # An episode marks its images and voices there too: they are no sheet.
            "sheet": GenerationSheetOut.model_validate(g.sheet)
            if g.sheet and "sheet_id" in g.sheet
            else None,
            "created_by": g.created_by,
            "created_at": g.created_at,
            "submitted_at": g.submitted_at,
            "finished_at": g.finished_at,
            "outputs": outputs,
        }

    @classmethod
    def of(cls, g: models.Generation, outputs: list[GenerationOutputOut]) -> GenerationOut:
        return cls(**cls.fields_of(g, outputs))


class GenerationDetailOut(GenerationOut):
    spec: GenerationSpec = Field(description="The spec as launched (no URL)")
    request: dict[str, Any] | None = Field(
        description="The exact provider request, written before submission"
    )
    request_hash: str | None = Field(description="sha256 of the canonical request")
    provider_job_id: str | None
    region: Region | None = Field(
        description="The zone a person drew (L2-03), also when the model took it as words"
    )
    children: list[UUID] = Field(description="Generations made from this one")

    @classmethod
    def detail(
        cls,
        g: models.Generation,
        outputs: list[GenerationOutputOut],
        children: list[UUID],
    ) -> GenerationDetailOut:
        return cls(
            **cls.fields_of(g, outputs),
            spec=GenerationSpec.model_validate(g.spec),
            request=g.request,
            request_hash=g.request_hash,
            provider_job_id=g.provider_job_id,
            region=None if g.region is None else Region.model_validate(g.region),
            children=children,
        )


class OutputPatch(_In):
    """Omitted fields are kept; `rating: null` or `note: null` clears them."""

    state: OutputState | None = Field(
        default=None, description="kept, or rejected (hidden, never deleted)"
    )
    rating: int | None = Field(default=None, ge=1, le=5)
    tags: list[str] | None = Field(default=None, max_length=50)
    suggested_tags: list[str] | None = Field(
        default=None, max_length=50, description="What is left of the suggestions"
    )
    attrs: ReferenceAttrs | None = Field(
        default=None, description="Only the fields given change; a null clears that field"
    )
    note: str | None = Field(default=None, max_length=2000)


class OutputsBulkIn(_In):
    """One change applied to a selection (step 9): tags added and removed, metadata set."""

    output_ids: list[UUID] = Field(min_length=1, max_length=200)
    add_tags: list[str] = Field(default=[], max_length=50)
    remove_tags: list[str] = Field(default=[], max_length=50)
    attrs: ReferenceAttrs | None = Field(
        default=None, description="Only the fields given change; a null clears that field"
    )
    state: OutputState | None = None


class ConceptIn(_In):
    output_id: UUID = Field(description="An image output of this exploration")


class VoiceChoiceIn(_In):
    output_id: UUID = Field(description="An audio output of this exploration: a preview, a line")
    entity_id: UUID | None = Field(
        default=None, description="Whose voice it becomes; default: the exploration's entity"
    )


class ReadyVoiceOut(BaseModel):
    """A ready voice of a model configured here."""

    backend_id: str
    voice_id: str
    library: str = Field(description="Whose voices they are (ElevenLabs)")
    gender: Literal["woman", "man", "neutral"]
    age: Literal["child", "young", "adult", "senior"]
    tones: list[str] = Field(description="In the creator's language, indicative")

    @classmethod
    def of(cls, v: LibraryVoice) -> ReadyVoiceOut:
        return cls(
            backend_id=v.backend_id,
            voice_id=v.voice.id,
            library=v.library,
            gender=v.voice.gender,
            age=v.voice.age,
            tones=v.voice.tones,
        )


class UniverseVoiceOut(BaseModel):
    """A character who has a voice."""

    entity_id: UUID
    name: str
    slug: str
    thumbnail_asset_id: UUID | None
    asset: AssetOut = Field(description="The sound that is their voice")
    speaks: bool = Field(description="A model configured here can speak with it")


class LineIn(_In):
    voice: VoiceRef
    text: str = Field(min_length=1, max_length=2000)
    speaker: str = Field(min_length=1, max_length=80, description="Shown on the line")
    index: int | None = Field(default=None, ge=0, le=999, description="Its place; default: order")


class LinesEstimateIn(_In):
    set: LinesKind = Field(description="audition: one line, several voices; or a dialogue")
    lines: list[LineIn] = Field(min_length=1, max_length=50)


class LinesIn(LinesEstimateIn):
    group_id: UUID | None = Field(
        default=None, description="The dialogue whose lines are said again (by index)"
    )
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the total, above confirm_above_usd"
    )


class LinesEstimateOut(BaseModel):
    lines_usd: list[float] = Field(description="Each line's cost, in the order asked")
    estimated_usd: float = Field(description="Their total: the amount a launch would reserve")
    caps: list[CapUsageOut]
    blocking: Literal["episode", "lab", "daily"] | None
    requires_confirmation: bool
    confirm_above_usd: float


class LinesOut(BaseModel):
    launch_id: UUID
    group_id: UUID = Field(description="The comparison or the dialogue: a redone line keeps it")
    generations: list[GenerationOut] = Field(description="One per line, in the order asked")


class VoiceChoiceOut(BaseModel):
    """Step 11: the voice the person chose, an approved reference of role voice."""

    output: GenerationOutputOut
    capsule_item: CapsuleItemOut


class ConceptOut(BaseModel):
    """Step 6: the draft's main image, and the candidate reference it became (not approved,
    not an anchor yet: a person decides at step 10)."""

    exploration: ExplorationOut
    output: GenerationOutputOut
    capsule_item: CapsuleItemOut


class SheetEstimateIn(_In):
    backend_id: str = Field(min_length=1)
    params: dict[str, str | int | float | bool] | None = Field(
        default=None, description="How the image model works; default: as a person last set it"
    )
    video_backend_id: str | None = Field(
        default=None,
        min_length=1,
        description="For the sets of clips; default: the video model of the studio",
    )
    sets: list[SheetSetRequest] = Field(
        default=[], max_length=10, description="Default: every set of the entity's kind"
    )


class SheetIn(_In):
    backend_id: str = Field(min_length=1)
    params: dict[str, str | int | float | bool] | None = Field(
        default=None, description="How the image model works; default: as a person last set it"
    )
    video_backend_id: str | None = Field(
        default=None,
        min_length=1,
        description="For the sets of clips; default: the video model of the studio",
    )
    sets: list[SheetSetRequest] = Field(min_length=1, max_length=10)
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the total, above confirm_above_usd"
    )


class SheetSetOut(BaseModel):
    set: str
    label: str
    hint: str | None = Field(default=None, description="What the set is for, when it says so")
    cells: list[SheetCellOut]
    free: str | None = Field(
        description="What an added cell names (expression, pose, setting…); null when it takes none"
    )
    media: Literal["image", "video"] = "image"
    estimated_usd: float | None = Field(
        description="Its generations, one per cell; null when not asked"
    )


class SheetEstimateOut(BaseModel):
    """Step 7: the cost of each set asked and their total, against the caps."""

    concept_asset_id: UUID = Field(description="The identity reference of every set")
    available: list[SheetSetOut] = Field(
        description="Every set of the kind a model can make here (preset cells)"
    )
    sets: list[SheetSetOut] = Field(description="The sets asked, priced")
    estimated_usd: float = Field(description="Their total: the amount a launch would reserve")
    caps: list[CapUsageOut]
    blocking: Literal["episode", "lab", "daily"] | None
    requires_confirmation: bool = Field(description="A launch must send confirm_usd ≥ the total")
    confirm_above_usd: float


class SheetOut(BaseModel):
    sheet_id: UUID
    generations: list[GenerationOut] = Field(
        description="One per cell, set by set in the order asked"
    )


class SheetChoiceIn(_In):
    output_id: UUID
    confirm: bool = Field(
        default=False,
        description="Required when the image's checks warn (409 cell_check_required otherwise)",
    )


class SheetChoiceOut(BaseModel):
    """The image a person keeps for a cell (ADR 0008)."""

    set: str
    cell: str
    output_id: UUID
    chosen_by: str
    chosen_at: datetime

    @classmethod
    def of(cls, c: models.SheetChoice) -> SheetChoiceOut:
        return cls(
            set=c.set_key,
            cell=c.cell_key,
            output_id=c.output_id,
            chosen_by=c.chosen_by,
            chosen_at=c.chosen_at,
        )


class SheetChoicesOut(BaseModel):
    items: list[SheetChoiceOut]


class SheetCellApprovalOut(BaseModel):
    """A cell approved in one gesture (ST-15): the image kept, its approved reference, and the
    references the cell held before, now retired."""

    choice: SheetChoiceOut
    item: CapsuleItemOut
    retired: list[UUID] = Field(description="Capsule items retired: the cell's former reference")


class SheetSignalOut(BaseModel):
    sheet_id: UUID
    signal: Literal["pause", "resume", "cancel"]
    running: bool = Field(description="False: the sheet had already finished")


class OutputsBulkOut(BaseModel):
    items: list[GenerationOutputOut] = Field(description="In the order of output_ids")


# ------------------------------------------------------------------ references (L1-04)
class ReferencePlanIn(_In):
    universe_id: UUID
    prompt_doc: PromptDoc
    backend_id: str = Field(min_length=1, description="Its reference limits bound the plan")
    operator: Operator = Field(
        default="generate", description="An image edit or variation keeps a place for its source"
    )
    camera_preset: str | None = Field(
        default=None, description="Entry of config/lab_presets.yaml (default: default_camera)"
    )
    outfits: dict[UUID, str] = Field(
        default={}, description="Outfit slug by entity id (the outfit selector)"
    )
    at: StoryTime | None = Field(
        default=None,
        description="Story time of the scene: canonical entities bring the capsule in force then "
        "(default: the latest)",
    )
    exploration_id: UUID | None = Field(
        default=None, description="Its pinned references and imported images join the plan"
    )
    overrides: list[ReferenceOverride] = Field(
        default=[], max_length=50, description="remove, replace, add, pin; applied by kind"
    )
    first_frame: UUID | Literal["none"] | None = Field(
        default=None,
        description="A new video: the image it starts from, or `none` of them, which then only "
        "inspire it. By default, the one image placed in the prompt or beside it",
    )
    bring_references: bool = Field(
        default=False,
        description="A video that starts from an image is sent it alone: also send the references "
        "of whoever is mentioned",
    )


class ReferenceProblemOut(BaseModel):
    code: str = Field(
        description="no_references, no_anchor, archived, dropped, over_limit, two_outfits"
    )
    message: str
    blocking: bool = Field(description="A launch would be refused until it is fixed")
    entity_id: UUID | None


class PlannedReferenceOut(BaseModel):
    reference: SpecReference = Field(description="As it goes into spec_draft.references")
    tag: str = Field(description="@Image1, @Video1… as the prompt names it")
    asset: AssetOut
    entity_name: str | None = Field(description="Current name of the entity it shows")


class ReferenceLimitsOut(BaseModel):
    images: int
    videos: int
    audios: int


class OutfitChoiceOut(BaseModel):
    slug: str | None = Field(description="null: the entity's usual look")
    label: str


class WardrobeOut(BaseModel):
    """The outfits a mentioned entity has approved references in (L2-02)."""

    entity_id: UUID
    name: str
    worn: str | None = Field(description="The one this plan shows (outfits[entity_id])")
    choices: list[OutfitChoiceOut]


class OpeningOut(BaseModel):
    """What a new video starts from: its `keyframe` references, in order."""

    first_asset_id: UUID
    last_asset_id: UUID | None = Field(description="The image it ends on, for a model that can")
    alone: bool = Field(description="No other reference goes: the video starts from that picture")
    left_out: list[str] = Field(description="The names of those whose references do not go")


class ReferencePlanOut(BaseModel):
    prompt: str = Field(description="The provider's text: mentions with their tags")
    prompt_doc: PromptDoc = Field(description="The prompt with each mention's current name")
    references: list[PlannedReferenceOut]
    problems: list[ReferenceProblemOut]
    limits: ReferenceLimitsOut = Field(description="What the model accepts for this operator")
    camera_preset: str
    planner_version: str
    wardrobes: list[WardrobeOut] = Field(
        default_factory=list, description="Mentioned entities with several looks to choose from"
    )
    opening: OpeningOut | None = Field(
        default=None, description="A new video that starts from an image; its others inspire it"
    )


class CameraPresetOut(BaseModel):
    id: str
    label: str
    yaw: int = Field(description="Same sense as capsule items: 0 = facing the camera")


# ------------------------------------------------------------------ assist (L1-05)
class _AssistIn(_In):
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the estimate, above confirm_above_usd"
    )


class StructureProfileIn(_AssistIn):
    action: Literal["structure_profile"] = "structure_profile"
    entity_id: UUID = Field(description="A draft")
    description: PromptDoc = Field(
        default_factory=PromptDoc, description="What the creator wrote, mentions included"
    )
    asset_ids: list[UUID] = Field(default=[], max_length=20, description="Imported images")
    mode: Mode = "copilot"


class ImprovePromptIn(_AssistIn):
    action: Literal["improve_prompt"] = "improve_prompt"
    universe_id: UUID
    prompt_doc: PromptDoc
    goal: str = Field(default="", max_length=500, description="What the change should achieve")
    backend_id: str | None = Field(
        default=None, description="The model the prompt is for (its media and name)"
    )
    mode: Mode = "copilot"


class SuggestTagsIn(_AssistIn):
    action: Literal["suggest_tags"] = "suggest_tags"
    output_ids: list[UUID] = Field(min_length=1, max_length=20)


class VoiceBriefIn(_AssistIn):
    action: Literal["voice_brief"] = "voice_brief"
    entity_id: UUID
    notes: str = Field(default="", max_length=2000, description="What the creator hears")
    mode: Mode = "copilot"


class SpeakerIn(_In):
    name: str = Field(min_length=1, max_length=80)
    entity_id: UUID | None = Field(default=None, description="Null: a voice with no character")


class VoiceDialogueIn(_AssistIn):
    action: Literal["voice_dialogue"] = "voice_dialogue"
    universe_id: UUID
    speakers: list[SpeakerIn] = Field(min_length=2, max_length=2)
    count: int = Field(default=4, ge=2, le=12, description="Lines")
    notes: str = Field(default="", max_length=2000, description="What it is about")
    mode: Mode = "copilot"


class LocationDirectionsIn(_AssistIn):
    action: Literal["location_directions"] = "location_directions"
    entity_id: UUID = Field(description="The place (a location draft)")
    count: int = Field(default=4, ge=2, le=6)
    notes: str = Field(default="", max_length=2000, description="What the creator has in mind")
    mode: Mode = "copilot"


class StyleDirectionsIn(_AssistIn):
    action: Literal["style_directions"] = "style_directions"
    universe_id: UUID
    idea: str = Field(default="", max_length=2000, description="What the creator has in mind")
    count: int = Field(default=4, ge=2, le=6)
    mode: Mode = "copilot"


class StyleGuideIn(_AssistIn):
    action: Literal["style_guide"] = "style_guide"
    universe_id: UUID
    asset_ids: list[UUID] = Field(min_length=1, max_length=3, description="The style images")
    mode: Mode = "copilot"


class CompareIdentityIn(_AssistIn):
    action: Literal["compare_identity"] = "compare_identity"
    entity_id: UUID = Field(description="Whose approved references the image is compared with")
    asset_id: UUID = Field(description="The image to compare")
    mode: Mode = "copilot"


AssistIn = Annotated[
    StructureProfileIn
    | ImprovePromptIn
    | SuggestTagsIn
    | VoiceBriefIn
    | VoiceDialogueIn
    | CompareIdentityIn
    | LocationDirectionsIn
    | StyleDirectionsIn
    | StyleGuideIn,
    Field(discriminator="action"),
]


class AssistRunOut(BaseModel):
    model: str
    attempts: int = Field(description="Calls made: an invalid answer is sent back to be fixed")
    cost_usd: float = Field(description="Every attempt, as settled in cost_ledger (scope lab)")
    trace_id: str = Field(description="Langfuse trace of the calls")


class StructureProfileOut(AssistRunOut):
    profile: EntityProfile = Field(description="Proposed: nothing is saved until applied")
    names: list[str] = Field(description="Other possible names")
    base_revision: int | None = Field(description="The profile revision it was made from")


class ImprovePromptOut(AssistRunOut):
    prompt_doc: PromptDoc = Field(description="Mentions still bound to their entities")
    changes: list[str] = Field(description="One line per change, explained")


class SuggestedTagsOut(BaseModel):
    output_id: UUID
    tags: list[str] = Field(description="Stored in suggested_tags, to accept or refuse")
    attrs: ReferenceAttrs = Field(description="Detected; stored in attrs.detected")


class SuggestTagsOut(AssistRunOut):
    items: list[SuggestedTagsOut]


class VoiceBriefOut(AssistRunOut):
    description: str = Field(description="English voice description for voice design")
    sample_text: str = Field(description="A line the previews speak")


class DialogueLineOut(BaseModel):
    speaker: int = Field(description="0 or 1: the speaker asked first or second")
    text: str


class VoiceDialogueOut(AssistRunOut):
    lines: list[DialogueLineOut]


class LocationDirectionOut(BaseModel):
    axis: Literal["architecture", "composition", "mood", "light"] = Field(
        description="What this direction changes"
    )
    title: str = Field(description="In the creator's language")
    pitch: str = Field(description="What makes it different, in the creator's language")
    prompt: str = Field(description="English image prompt, one generation")


class LocationDirectionsOut(AssistRunOut):
    directions: list[LocationDirectionOut]


class StyleDirectionOut(BaseModel):
    axis: Literal["line", "colour", "light", "texture"] = Field(
        description="What this look changes"
    )
    title: str = Field(description="In the creator's language")
    pitch: str = Field(description="What makes it different, in the creator's language")
    prompt: str = Field(description="English image prompt, one generation")


class StyleDirectionsOut(AssistRunOut):
    directions: list[StyleDirectionOut]


class StyleGuideOut(AssistRunOut):
    guide: str = Field(description="Proposed, in the creator's language: a person adopts it")


class IdentityAspectOut(BaseModel):
    aspect: Literal["face", "silhouette", "hair", "clothes", "style"]
    verdict: Literal["same", "differs", "unclear"] = Field(
        description="unclear: the image does not show this aspect well enough"
    )
    note: str = Field(description="What Claude sees, in the creator's language")


class CompareIdentityOut(AssistRunOut):
    """A description for a person to weigh: no score, no confidence (ST-17)."""

    asset_id: UUID
    references: list[UUID] = Field(description="The approved references' assets sent, in order")
    aspects: list[IdentityAspectOut] = Field(description="face, silhouette, hair, clothes, style")
    summary: str


class AssistEstimateOut(BaseModel):
    action: str
    model: str
    estimated_usd: float = Field(description="What one attempt reserves (its most expensive case)")
    max_usd: float = Field(description="If every attempt were needed")
    caps: list[CapUsageOut]
    blocking: Literal["episode", "lab", "daily"] | None
    requires_confirmation: bool
    confirm_above_usd: float


# ------------------------------------------------------------------ canon entry (L1-10)
class CanonizeIn(_In):
    """Step 13: where and when the entity enters the story. Give `story_pos` or `at` (story
    positions pass 2^53 from episode 32 on: browsers send `at`); neither is the start of
    episode 0, the universe's founding facts."""

    branch: str = Field(default="main", min_length=1, description="main or an open episode branch")
    story_pos: int | None = Field(default=None, ge=0, description="Story time of the entry")
    at: StoryTime | None = Field(default=None, description="The same, readable")
    wear: bool = Field(
        default=False, description="An outfit: its wearer puts it on at that time (L2-02)"
    )

    @model_validator(mode="after")
    def _one_time(self) -> CanonizeIn:
        if self.story_pos is not None and self.at is not None:
            raise ValueError("give story_pos or at, not both")
        return self

    @property
    def pos(self) -> int:
        if self.at is not None:
            return self.at.pos
        return self.story_pos or 0


class PublishVersionIn(_In):
    """The next capsule version (L2-05): where, and from when it is in force."""

    branch: str = Field(default="main", min_length=1, description="main or an open episode branch")
    at: StoryTime = Field(description="Story time from which scenes use it")


class VersionItemOut(BaseModel):
    asset: AssetOut
    role: RefRole
    label: str
    anchor: bool = Field(description="An official reference in that version")


class CapsuleVersionOut(BaseModel):
    """A published version of a capsule: its content never changes."""

    version: int
    manifest_sha256: str
    branch: str
    since: StoryTime = Field(description="Story time from which it is in force")
    published_at: datetime
    in_force: bool = Field(description="The one used when no episode is given")
    items: list[VersionItemOut] | None = Field(
        description="The references it holds, official first (null if its manifest is lost)"
    )


class WorkingCopyOut(BaseModel):
    """The approved references compared with the version in force."""

    changed: bool
    added: list[AssetOut] = Field(description="Approved since")
    removed: list[AssetOut] = Field(description="No longer approved")


class CapsuleVersionsOut(BaseModel):
    versions: list[CapsuleVersionOut] = Field(description="Oldest first")
    working: WorkingCopyOut
    pending: ChangeSetOut | None = Field(
        description="The proposal that would publish a version, while it waits"
    )


class RestoredOut(BaseModel):
    version: int
    approved: int = Field(description="References approved again")
    set_aside: int = Field(description="References approved since, back to review")


class LineageUseOut(BaseModel):
    """A media as a reference of an entity."""

    entity_id: UUID
    slug: str
    name: str
    kind: str
    role: CapsuleRole
    status: CapsuleStatus
    anchor: bool
    versions: list[int] = Field(description="Published capsule versions that hold it")


class LineageNodeOut(BaseModel):
    asset: AssetOut
    depth: int = Field(description="Negative before the media asked about, positive after")
    output_id: UUID | None = Field(description="Null for an imported media")
    generation_id: UUID | None
    exploration_id: UUID | None
    model: str | None
    operator: str | None
    prompt: str | None
    created_at: datetime
    used_by: list[LineageUseOut]


class LineageEdgeOut(BaseModel):
    source: UUID = Field(description="Asset it comes from")
    target: UUID
    kind: Literal["edited", "reference"]


class LineageOut(BaseModel):
    """Where a media comes from and what came of it (L2-05)."""

    focus: UUID = Field(description="Asset asked about")
    nodes: list[LineageNodeOut]
    edges: list[LineageEdgeOut]
    truncated: bool = Field(description="More exists beyond what is shown")


class LookOut(BaseModel):
    """One outfit of a character's wardrobe (L2-02)."""

    slug: str
    name: str
    entity_id: UUID | None
    lifecycle: str | None
    exploration_id: UUID | None = Field(description="Where it was made, to go on with it")
    asset_id: UUID | None = Field(description="An image that shows it")
    images: int = Field(description="Approved references of the character in it")
    version: int | None = Field(description="Capsule version that brought it into the story")
    since: StoryTime | None = Field(description="From when it can be worn in the story")
    worn: bool = Field(description="What the character has on at the end of the story so far")


class WearerOut(BaseModel):
    entity_id: UUID
    slug: str
    name: str
    version: int = Field(description="Capsule version in force from the story time chosen")


class CanonEntryOut(BaseModel):
    """Step 13: the change set that brings the entity into the canon, with the capsule version
    it publishes. Approval goes through POST /change-sets/{id}/approve."""

    entity_id: UUID
    change_set: ChangeSetOut
    manifest: CapsuleManifest | None = Field(
        description="The capsule version the change set publishes (approved references)"
    )
    manifest_asset_id: UUID | None
    gaps: list[str] = Field(description="Required checklist lines still missing (accepted)")
    wearer: WearerOut | None = Field(
        default=None, description="An outfit's: who gets it in their capsule, and its version"
    )


# ------------------------------------------------------------------ Claude's panel (L1-12)
ChatWorkspace = Literal["lab", "world", "production"]


class ChatSelectedIn(_In):
    kind: Literal["entity", "output", "reference", "shot"] = Field(
        description="An entity, a generation output, a capsule reference (its item id), or a "
        "shot of the episode on screen"
    )
    id: UUID


class ChatIn(_In):
    """A message to Claude with what is on screen: the workspace decides the agent (the art
    director in the Lab and the library), the selection is its context."""

    universe_id: UUID
    workspace: ChatWorkspace
    exploration_id: UUID | None = Field(
        default=None, description="The conversation of this exploration; its generations"
    )
    episode_id: UUID | None = None
    mode: Mode = Field(default="copilot", description="Director, Copilot or Autopilot")
    message: PromptDoc = Field(description="Mentions bound to entities, as in a prompt")
    selection: list[ChatSelectedIn] = Field(default=[], max_length=50)
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the estimate, above confirm_above_usd"
    )


class ChatEstimateIn(ChatIn):
    message: PromptDoc = Field(
        default_factory=PromptDoc, description="May be empty: the selection weighs most"
    )


class ChatCardEstimateOut(BaseModel):
    """What launching a card's variants would cost now."""

    estimated_usd: float
    blocking: Literal["episode", "lab", "daily"] | None
    requires_confirmation: bool

    @classmethod
    def of(cls, estimate: Estimate) -> ChatCardEstimateOut:
        blocking = estimate.blocking
        return cls(
            estimated_usd=float(estimate.usd),
            blocking=None if blocking is None else blocking.scope,
            requires_confirmation=estimate.requires_confirmation,
        )


class ComparedImageOut(ComparedImage):
    asset: AssetOut = Field(description="The image Claude looked at (a video's poster)")


class ComparisonCardOut(ComparisonCard):
    items: list[ComparedImageOut]  # type: ignore[assignment]


class GenerationCardOut(GenerationCard):
    estimate: ChatCardEstimateOut | None = Field(
        description="Now, for a card not launched yet; null once launched"
    )
    total_usd: float = Field(description="The launchable variants' estimates, added")


class ScriptChangeOut(BaseModel):
    sign: Literal["added", "removed", "kept"] = Field(
        description="Against the script the proposal was written from"
    )
    subject_id: UUID | None = Field(description="Whom it happens to")
    event: dict[str, Any] = Field(description="The event, as a change set holds it")


class ScriptCardOut(ScriptCard):
    """A script of the showrunner, not taken yet: nothing in the episode has changed."""

    changes: list[ScriptChangeOut] = Field(description="What it changes in the canon")
    stale: bool = Field(description="The episode holds another script since: ask for it again")
    estimate: ChatCardEstimateOut | None = Field(
        description="What approving it launches (its shot list); null once decided or stale"
    )


ChatCardOut = Annotated[
    ComparisonCardOut | GenerationCardOut | AutopilotCard | ScriptCardOut | ConflictCard | RedoCard,
    Field(discriminator="kind"),
]


class ChatMessageOut(BaseModel):
    id: UUID
    universe_id: UUID
    workspace: ChatWorkspace
    exploration_id: UUID | None
    episode_id: UUID | None
    role: Literal["user", "assistant"]
    created_at: datetime
    text: str
    prompt_doc: PromptDoc | None = Field(description="The person's message as written")
    mode: Mode | None = Field(description="The mode the person was in")
    selection: list[ChatSelectedIn] = Field(description="What was selected when it was sent")
    cards: list[ChatCardOut] = Field(description="Claude's proposals, applied by a person")
    model: str | None
    attempts: int | None
    cost_usd: float | None
    trace_id: str | None


class ChatLaunchIn(_In):
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the card's total, above confirm_above_usd"
    )


class ChatModelIn(_In):
    """The model of a card, chosen by a person before launching it (ST-35, ST-51)."""

    backend_id: str = Field(min_length=1)
    params: dict[str, str | int | float | bool] = Field(
        default={}, description="How it works; what is left out stays as it was last set"
    )


class ChatDecisionIn(_In):
    """A person's word on a card of the showrunner (M5-06)."""

    decision: Literal["approve", "use", "refuse"] = Field(
        description="approve: launch it, or approve the script; use: put the script under review"
    )
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the estimate, above confirm_above_usd"
    )


class ChatLaunchOut(BaseModel):
    message: ChatMessageOut = Field(description="The answer, its card marked launched")
    generations: list[GenerationOut] = Field(description="One per variant launched")


# ------------------------------------------------------------------ costs (ST-12)
class CostTotalsOut(BaseModel):
    calls: int = Field(description="Calls settled; a refused one costs nothing")
    estimated_usd: float = Field(description="Sum of the estimates shown at launch")
    reserved_usd: float = Field(description="Held now by calls not settled yet")
    spent_usd: float = Field(description="Settled, plus the corrections")
    settled: dict[str, float] = Field(
        description="Settled per basis: estimate (our rules), provider (its figure), fake"
    )
    adjusted: dict[str, float] = Field(
        description="Corrections per basis: repricing (our rules), reconciliation (billing)"
    )
    provider_usd: float = Field(description="The part that rests on the provider's figures")

    @classmethod
    def of(cls, t: Totals) -> CostTotalsOut:
        return cls(
            calls=t.calls,
            estimated_usd=float(t.estimated_usd),
            reserved_usd=float(t.reserved_usd),
            spent_usd=float(t.spent_usd),
            settled={k: float(v) for k, v in t.settled.items()},
            adjusted={k: float(v) for k, v in t.adjusted.items()},
            provider_usd=float(t.provider_usd),
        )


class CostGroupOut(BaseModel):
    key: str = Field(
        description="Day, space (lab, episode, system), model, or the id of an entity, exploration "
        "or episode; empty for what belongs to none"
    )
    label: str | None = Field(description="Its name; null when it has none")
    universe: str | None = Field(default=None, description="Slug, to open it")
    slug: str | None = Field(default=None, description="Of an entity")
    number: int | None = Field(default=None, description="Of an episode")
    totals: CostTotalsOut


class CostDayOut(BaseModel):
    day: date
    totals: CostTotalsOut
    spaces: dict[str, float] = Field(description="Spent, per space")


class CostAdjustmentOut(BaseModel):
    basis: Literal["repricing", "reconciliation"]
    usd: float
    note: str


class GenerationCostOut(BaseModel):
    generation_id: UUID
    created_at: datetime
    backend_id: str
    media: str
    operator: str
    status: str
    exploration_id: UUID | None
    exploration_title: str | None
    entity_id: UUID | None
    entity_name: str | None
    episode_id: UUID | None
    episode_number: int | None
    estimated_usd: float
    settled_usd: float | None
    settled_basis: Literal["estimate", "provider", "fake"] | None
    adjustments: list[CostAdjustmentOut]
    cost_usd: float = Field(description="Settled plus corrections")
    provider_request_id: str | None

    @classmethod
    def of(cls, c: GenerationCost) -> GenerationCostOut:
        return cls(
            generation_id=c.generation_id,
            created_at=c.created_at,
            backend_id=c.backend_id,
            media=c.media,
            operator=c.operator,
            status=c.status,
            exploration_id=c.exploration_id,
            exploration_title=c.exploration_title,
            entity_id=c.entity_id,
            entity_name=c.entity_name,
            episode_id=c.episode_id,
            episode_number=c.episode_number,
            estimated_usd=float(c.estimated_usd),
            settled_usd=None if c.settled_usd is None else float(c.settled_usd),
            settled_basis=c.settled_basis,
            adjustments=[
                CostAdjustmentOut(basis=b, usd=float(u), note=n) for b, u, n in c.adjustments
            ],
            cost_usd=float(c.cost_usd),
            provider_request_id=c.provider_request_id,
        )


class CostReportOut(BaseModel):
    """What the cost ledger says of a period. Every grouping adds up to `totals`."""

    since: datetime
    timezone: str = Field(description="Of the days, as the daily cap counts them")
    totals: CostTotalsOut
    by_day: list[CostDayOut] = Field(description="Most recent first; a day without calls is absent")
    by_space: list[CostGroupOut]
    by_model: list[CostGroupOut]
    by_entity: list[CostGroupOut]
    by_exploration: list[CostGroupOut]
    by_episode: list[CostGroupOut]
    unassigned: CostTotalsOut | None = Field(
        description="Of one universe: calls the studio ties to none (Claude, asked in the Lab), "
        "not in `totals`. Null for the whole studio, where they are counted."
    )
    generations: list[GenerationCostOut] = Field(description="Most recent first (200 at most)")

    @classmethod
    def of(cls, r: CostReport, timezone: str, model_label: Callable[[str], str | None]) -> Self:
        def groups(items: dict[str, Totals], name: Callable[[str], Named | None]) -> Any:
            out = []
            for key, totals in items.items():
                named = name(key) if key else None
                out.append(
                    CostGroupOut(
                        key=key,
                        label=named.label if named else None,
                        universe=named.universe if named else None,
                        slug=named.slug if named else None,
                        number=named.number if named else None,
                        totals=CostTotalsOut.of(totals),
                    )
                )
            return sorted(
                out,
                key=lambda g: (g.totals.spent_usd + g.totals.reserved_usd, g.totals.calls),
                reverse=True,
            )

        def of_model(key: str) -> Named | None:
            label = model_label(key)
            return Named(label) if label else None

        return cls(
            since=r.since,
            timezone=timezone,
            totals=CostTotalsOut.of(r.totals),
            by_day=[
                CostDayOut(
                    day=date.fromisoformat(day),
                    totals=CostTotalsOut.of(r.by_day[day]),
                    spaces={k: float(v) for k, v in r.by_day_space.get(day, {}).items()},
                )
                for day in sorted(r.by_day, reverse=True)
            ],
            by_space=groups(r.by_space, lambda _: None),
            by_model=groups(r.by_model, of_model),
            by_entity=groups(r.by_entity, r.names.get),
            by_exploration=groups(r.by_exploration, r.names.get),
            by_episode=groups(r.by_episode, r.names.get),
            unassigned=CostTotalsOut.of(r.unassigned) if r.unassigned else None,
            generations=[GenerationCostOut.of(g) for g in r.generations],
        )


class RepricingOut(BaseModel):
    settlement_id: UUID
    generation_id: UUID | None
    provider: str
    settled_at: datetime
    units: float
    unit: str
    settled_usd: float
    correct_usd: float
    delta_usd: float
    rate: PriceRateOut
    note: str

    @classmethod
    def of(cls, r: Repricing) -> RepricingOut:
        rate = PriceRateOut.of(r.rate, UNIT_OF_LEDGER.get(r.unit, "second"))
        assert rate is not None
        return cls(
            settlement_id=r.settlement_id,
            generation_id=r.generation_id,
            provider=r.provider,
            settled_at=r.settled_at,
            units=float(r.units),
            unit=r.unit,
            settled_usd=float(r.settled_usd),
            correct_usd=float(r.correct_usd),
            delta_usd=float(r.delta_usd),
            rate=rate,
            note=r.note(),
        )


class PriceCheckOut(BaseModel):
    backend_id: str
    endpoint_id: str
    our_unit: str
    our_usd: float | None
    fal_unit: str | None
    fal_usd: float | None
    status: Literal["match", "differs", "missing", "usage"] = Field(
        description="usage: billed per token, fal reports each call's cost"
    )

    @classmethod
    def of(cls, c: PriceCheck) -> PriceCheckOut:
        return cls(
            backend_id=c.backend_id,
            endpoint_id=c.endpoint_id,
            our_unit=c.our_unit,
            our_usd=None if c.our_usd is None else float(c.our_usd),
            fal_unit=c.fal_unit,
            fal_usd=None if c.fal_usd is None else float(c.fal_usd),
            status=c.status,
        )


class ReconcileIn(_In):
    since: datetime | None = Field(default=None, description="30 days back by default")


class ReconciliationOut(BaseModel):
    since: datetime
    events: int = Field(description="fal billing events read")
    matched: int = Field(description="Settlements found in fal's billing")
    adjusted: int = Field(description="Of which corrected")
    adjusted_usd: float
    unmatched_events: int = Field(description="Billed by fal, unknown here")
    without_event: int = Field(description="Settled here, not (yet) in fal's billing")

    @classmethod
    def of(cls, r: Reconciliation) -> ReconciliationOut:
        return cls(
            since=r.since,
            events=r.events,
            matched=r.matched,
            adjusted=len(r.adjusted),
            adjusted_usd=float(sum((d for _, d in r.adjusted), Decimal(0))),
            unmatched_events=r.unmatched_events,
            without_event=r.without_event,
        )
