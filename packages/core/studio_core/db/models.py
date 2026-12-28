"""SQLAlchemy 2 typed models: a faithful mirror of the schema migrations/sql builds.

The SQL migration is the contract (docs/plan.md, section 7); these classes exist for typed
queries. `tests/integration/test_migrations.py` fails if they drift from the migrated schema.
Allowed values of `check (... in (...))` columns are exposed as tuples for reuse.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ENTITY_KINDS = ("character", "location", "prop", "outfit", "voice", "creature", "faction")
# Revision 2 (L1-01): a draft keeps its id up to canon. Only ChangeSetService.apply() and
# BranchService.publish() write approved or canonical (docs/plan.md section 7).
LIFECYCLES = ("draft", "candidate", "approved", "canonical", "archived")
NOT_IN_CANON = ("draft", "candidate")
BRANCH_STATUSES = ("open", "merged", "abandoned")
AUTHOR_KINDS = ("agent", "human", "perception")
CHANGE_SET_STATUSES = (
    "proposed",
    "invalid",
    "awaiting_approval",
    "approved",
    "applied",
    "rejected",
    "conflicted",
)
ASSET_KINDS = ("image", "video", "audio", "mesh", "splat", "text", "json", "timeline")
CAPSULE_ROLES = (
    "anchor",
    "view",
    "expression",
    "outfit",
    "detail",
    "motion",
    "voice",
    "negative",
    "style",
    "plate",
)
CAPSULE_STATUSES = ("candidate", "approved", "retired")
EPISODE_STATUSES = (
    "draft",
    "planning",
    "script_review",
    "blocking",
    "animatic_review",
    "generating",
    "paused_budget",
    "final_review",
    "publishing",
    "published",
    "abandoned",
)
SHOT_STATUSES = (
    "planned",
    "blocked",
    "animatic_ok",
    "generating",
    "candidate",
    "needs_review",
    "approved",
    "rejected",
)
TAKE_STATUSES = (
    "queued",
    "submitted",
    "budget_blocked",
    "running",
    "provider_failed",
    "abandoned",
    "stored",
    "perceiving",
    "failed_qc",
    "needs_review",
    "accepted",
    "repairing",
    "rejected",
    "superseded",
)
TAKE_OPERATORS = (
    "generate",
    "edit",
    "trim_continue",
    "redub",
    "regenerate_shot",
    "regenerate_unit",
    "adopt",
)
SEVERITIES = ("low", "medium", "high", "blocker")
DEFECT_ORIGINS = ("perception", "human")
DEFECT_STATUSES = ("open", "repairing", "fixed", "accepted", "wontfix")
REVIEW_ITEM_TYPES = (
    "take",
    "shot",
    "change_set",
    "capsule_item",
    "episode",
    "generation_output",
)
VERDICTS = ("accept", "reject", "fix")
COST_KINDS = ("reservation", "settlement", "release", "adjustment")
# What an amount rests on (ST-12, ADR 0006): our price rules, the provider's own figure, a
# test back end, or a correction (of our rules, or from the provider's billing).
COST_BASES = ("estimate", "provider", "fake", "repricing", "reconciliation")
# Kinds that count as money spent: settlements, and the adjustments that correct them.
SPENT_KINDS = ("settlement", "adjustment")
COST_SCOPES = ("episode", "lab", "system", "distribution")
CHAT_ROLES = ("user", "assistant", "tool")
CHAT_WORKSPACES = ("lab", "world", "production")
MODES = ("director", "copilot", "autopilot")
EXPLORATION_KINDS = ("character", "location", "prop", "outfit", "voice", "scene", "style", "free")
EXPLORATION_STATUSES = ("active", "archived")
AUTOPILOT_STATUSES = ("running", "paused", "stopped", "completed", "cancelled")
AUTOPILOT_OPEN = ("running", "paused", "stopped")  # one at most per exploration
TRIAL_STATUSES = ("filming", "judged", "failed")
GENERATION_MEDIA = ("image", "video", "audio")
GENERATION_OPERATORS = (
    "generate",
    "edit",
    "continue",
    "variation",
    "tts",
    "voice_design",
    "upscale",
)
GENERATION_STATUSES = (
    "queued",
    "submitted",
    "running",
    "completed",
    "failed",
    "cancelled",
    "budget_blocked",
)
OUTPUT_STATES = ("new", "kept", "rejected")
NETWORKS = ("tiktok", "instagram", "youtube", "facebook", "x")
ACCOUNT_STATES = ("connected", "reconnect", "blocked", "gone")
# draft: a card nobody confirmed. scheduled: confirmed, waiting for its hour. sending: leaving.
# sent: the service has it. attention: only a person can go on (`problem` says why).
PUBLICATION_STATES = (
    "draft",
    "scheduled",
    "sending",
    "sent",
    "published",
    "failed",
    "attention",
    "cancelled",
)
PUBLICATION_EVENTS = ("decision", "exchange", "message", "state")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} in ({', '.join(repr(v) for v in values)})"


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _fk(target: str, **kw: Any) -> ForeignKey:
    return ForeignKey(target, **kw)


class Base(DeclarativeBase):
    metadata = MetaData()


UUID = PG_UUID(as_uuid=True)


# =================================================================== Canon
class Universe(Base):
    __tablename__ = "universes"

    id: Mapped[uuid.UUID] = _uuid_pk()
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    bible_md: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    style: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = _created_at()


class Entity(Base):
    __tablename__ = "entities"
    __table_args__ = (
        CheckConstraint(_in("kind", ENTITY_KINDS), name="entities_kind_check"),
        CheckConstraint(_in("lifecycle", LIFECYCLES), name="entities_lifecycle_check"),
        # An archived entity frees its slug.
        Index(
            "entities_slug_live_idx",
            "universe_id",
            "slug",
            unique=True,
            postgresql_where=text("lifecycle <> 'archived'"),
        ),
        Index("entities_lifecycle_idx", "universe_id", "lifecycle", "kind"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description_short: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    lifecycle: Mapped[str] = mapped_column(Text, nullable=False, server_default="canonical")
    created_by: Mapped[str] = mapped_column(Text, nullable=False, server_default="system")
    # Main image (library, mentions).
    thumbnail_asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("assets.id"))
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    created_at: Mapped[datetime] = _created_at()


class EntityProfile(Base):
    """Revisions of a draft's profile (append-only)."""

    __tablename__ = "entity_profiles"
    __table_args__ = (UniqueConstraint("entity_id", "revision"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("entities.id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    profile: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # EntityProfile
    source: Mapped[str] = mapped_column(Text, nullable=False)  # 'human:<email>' | 'agent:<name>'
    created_at: Mapped[datetime] = _created_at()


class Branch(Base):
    __tablename__ = "branches"
    __table_args__ = (
        CheckConstraint(_in("status", BRANCH_STATUSES), name="branches_status_check"),
    )

    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), primary_key=True)
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    base_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    created_at: Mapped[datetime] = _created_at()


class ChangeSet(Base):
    __tablename__ = "change_sets"
    __table_args__ = (
        ForeignKeyConstraint(["universe_id", "branch"], ["branches.universe_id", "branches.name"]),
        CheckConstraint(_in("author_kind", AUTHOR_KINDS), name="change_sets_author_kind_check"),
        CheckConstraint(_in("status", CHANGE_SET_STATUSES), name="change_sets_status_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    branch: Mapped[str] = mapped_column(Text, nullable=False)
    base_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    author_kind: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    ops: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    validation: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = _created_at()
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        ForeignKeyConstraint(["universe_id", "branch"], ["branches.universe_id", "branches.name"]),
        Index("events_subject_idx", "universe_id", "branch", "subject_id", "story_pos"),
        Index("events_type_idx", "universe_id", "type"),
        Index(
            "events_payload_idx",
            "payload",
            postgresql_using="gin",
            postgresql_ops={"payload": "jsonb_path_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)  # UUIDv7, set by the app
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True, nullable=False)
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    branch: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("entities.id"))
    story_pos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    source: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    change_set_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("change_sets.id"))
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("events.id"))


class EntityStateSnapshot(Base):
    __tablename__ = "entity_state_snapshots"

    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    branch: Mapped[str] = mapped_column(Text, primary_key=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("entities.id"), primary_key=True)
    story_pos: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    last_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


# =================================================================== Storage
class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (CheckConstraint(_in("kind", ASSET_KINDS), name="assets_kind_check"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    sha256: Mapped[str] = mapped_column(CHAR(64), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    mime: Mapped[str] = mapped_column(Text, nullable=False)
    bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = _created_at()


class CapsuleItem(Base):
    __tablename__ = "capsule_items"
    __table_args__ = (
        CheckConstraint(_in("role", CAPSULE_ROLES), name="capsule_items_role_check"),
        CheckConstraint(_in("status", CAPSULE_STATUSES), name="capsule_items_status_check"),
        Index(
            "capsule_embedding_idx",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("entities.id"), nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("assets.id"), nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    view_yaw: Mapped[int | None] = mapped_column(SmallInteger)
    view_pitch: Mapped[int | None] = mapped_column(SmallInteger)
    outfit_slug: Mapped[str | None] = mapped_column(Text)
    is_anchor: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="candidate")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()
    attrs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    suggested_tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    source_output_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("generation_outputs.id"))
    scores: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")


class AssetEmbedding(Base):
    """The vector of an image by one model, whatever the image is used for (ADR 0009)."""

    __tablename__ = "asset_embeddings"
    __table_args__ = (
        Index(
            "asset_embeddings_vector_idx",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("assets.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(1024), nullable=False)
    created_at: Mapped[datetime] = _created_at()


class Stage(Base):
    __tablename__ = "stages"
    __table_args__ = (UniqueConstraint("location_entity_id", "version"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    location_entity_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("entities.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    scene_asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("assets.id"))
    # {room, blocks}: the grey model, in metres (ADR 0018, `studio_core/stages/model.py`)
    scenery: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    marks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, server_default="[]")
    cameras: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    lights: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, server_default="[]")
    meters_per_unit: Mapped[Decimal] = mapped_column(Numeric, nullable=False, server_default="1")


# =================================================================== Creative Lab (revision 2)
class Exploration(Base):
    __tablename__ = "explorations"
    __table_args__ = (
        CheckConstraint(_in("kind", EXPLORATION_KINDS), name="explorations_kind_check"),
        CheckConstraint(_in("mode", MODES), name="explorations_mode_check"),
        CheckConstraint(_in("status", EXPLORATION_STATUSES), name="explorations_status_check"),
        CheckConstraint("step between 1 and 14", name="explorations_step_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    # The entity worked on (draft or canonical), when there is only one.
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("entities.id"))
    brief: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    # Temporary pinned references (ReferenceItem[]).
    pinned_refs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    mode: Mapped[str] = mapped_column(Text, nullable=False, server_default="copilot")
    envelope: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # Autopilot limits
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    step: Mapped[int | None] = mapped_column(SmallInteger)  # S5 journey step to reopen (ADR 0005)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AutopilotRun(Base):
    """One conducted run of a guided journey (L2-09, ADR 0012): its limits, what it did and why
    it stopped. What it spent is read from the ledger (`cost_ledger.autopilot_run_id`)."""

    __tablename__ = "autopilot_runs"
    __table_args__ = (
        CheckConstraint(_in("status", AUTOPILOT_STATUSES), name="autopilot_runs_status_check"),
        Index("autopilot_runs_exploration_idx", "exploration_id", text("created_at DESC")),
        Index(
            "autopilot_runs_open_idx",
            "exploration_id",
            unique=True,
            postgresql_where=text(_in("status", AUTOPILOT_OPEN)),
        ),
        Index("autopilot_runs_universe_idx", "universe_id", "status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    exploration_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("explorations.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="running")
    envelope: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, server_default="[]")
    stop: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Doubts a person answered « continue »: the run does not stop on them again.
    accepted: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    instruction: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Generation(Base):
    """One provider call, Lab or production. `request` and `request_hash` are written before
    submit (CLAUDE.md rule 7)."""

    __tablename__ = "generations"
    __table_args__ = (
        CheckConstraint(_in("media", GENERATION_MEDIA), name="generations_media_check"),
        CheckConstraint(_in("operator", GENERATION_OPERATORS), name="generations_operator_check"),
        CheckConstraint(_in("status", GENERATION_STATUSES), name="generations_status_check"),
        Index("generations_feed_idx", "universe_id", text("created_at DESC")),
        Index("generations_exploration_idx", "exploration_id", text("created_at DESC")),
        Index("generations_status_idx", "status"),
        Index(
            "generations_mentions_idx",
            "prompt_doc",
            postgresql_using="gin",
            postgresql_ops={"prompt_doc": "jsonb_path_ops"},
        ),
        Index(
            "generations_sheet_idx",
            text("(sheet->>'sheet_id')"),
            postgresql_where=text("sheet IS NOT NULL"),
        ),
        Index(
            "generations_autopilot_idx",
            "autopilot_run_id",
            postgresql_where=text("autopilot_run_id IS NOT NULL"),
        ),
        Index("generations_shot_idx", "shot_id", postgresql_where=text("shot_id IS NOT NULL")),
        Index(
            "generations_episode_idx",
            "episode_id",
            text("created_at DESC"),
            postgresql_where=text("episode_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    exploration_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("explorations.id"))
    episode_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("episodes.id"))
    media: Mapped[str] = mapped_column(Text, nullable=False)
    operator: Mapped[str] = mapped_column(Text, nullable=False)
    backend_id: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # GenerationSpec, no URL
    prompt_doc: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    request: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    request_hash: Mapped[str | None] = mapped_column(CHAR(64))
    provider_job_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    estimated_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), nullable=False, server_default="0"
    )
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False, server_default="0")
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Variation, edit, continuation.
    parent_generation_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("generations.id"))
    source_output_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID,
        _fk("generation_outputs.id", use_alter=True, name="generations_source_output_id_fkey"),
    )
    region: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # Region
    instruction: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    mode: Mapped[str] = mapped_column(Text, nullable=False, server_default="copilot")
    # Character sheet: {sheet_id, set, cells: [{key, label, attrs}]}; cell i labels output i.
    sheet: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # What the provider said about the call (ST-12): request_id, reported cost, usage.
    billing: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # The Autopilot run that launched it: its cost counts on the run's envelope (L2-09).
    autopilot_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID,
        _fk("autopilot_runs.id", ondelete="SET NULL", name="generations_autopilot_run_id_fkey"),
    )
    # The shot it was made for (M5, ADR 0014): a key image, a temporary voice.
    shot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID, _fk("shots.id", ondelete="SET NULL", name="generations_shot_id_fkey")
    )
    created_by: Mapped[str] = mapped_column(Text, nullable=False)  # e-mail or 'agent:<name>'
    created_at: Mapped[datetime] = _created_at()
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GenerationOutput(Base):
    """An output exists only once copied to our store (rule 6); a rejected one is hidden by
    default, never deleted."""

    __tablename__ = "generation_outputs"
    __table_args__ = (
        UniqueConstraint("generation_id", "index"),
        CheckConstraint(_in("state", OUTPUT_STATES), name="generation_outputs_state_check"),
        CheckConstraint("rating between 1 and 5", name="generation_outputs_rating_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("generations.id", ondelete="CASCADE"), nullable=False
    )
    index: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("assets.id"), nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="new")
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    suggested_tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    attrs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    scores: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class SavedFilter(Base):
    """Filters a person keeps under a name (L2-11, ADR 0013)."""

    __tablename__ = "saved_filters"
    __table_args__ = (
        CheckConstraint(_in("screen", ("gallery",)), name="saved_filters_screen_check"),
        CheckConstraint("length(btrim(name)) between 1 and 80", name="saved_filters_name_check"),
        UniqueConstraint("universe_id", "screen", "name", name="saved_filters_name_key"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("universes.id", ondelete="CASCADE"), nullable=False
    )
    screen: Mapped[str] = mapped_column(Text, nullable=False, server_default="gallery")
    name: Mapped[str] = mapped_column(Text, nullable=False)
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class SheetChoice(Base):
    """The image a person keeps for a cell of a sheet (ADR 0008)."""

    __tablename__ = "sheet_choices"
    __table_args__ = (
        UniqueConstraint("exploration_id", "set_key", "cell_key", name="sheet_choices_cell_key"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    exploration_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("explorations.id", ondelete="CASCADE"), nullable=False
    )
    set_key: Mapped[str] = mapped_column(Text, nullable=False)
    cell_key: Mapped[str] = mapped_column(Text, nullable=False)
    output_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("generation_outputs.id", ondelete="CASCADE"), nullable=False
    )
    chosen_by: Mapped[str] = mapped_column(Text, nullable=False)
    chosen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# =================================================================== Production
class Series(Base):
    __tablename__ = "series"
    __table_args__ = (UniqueConstraint("universe_id", "slug"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text('\'{"aspect":"9:16","target_seconds":45}\'')
    )


class Episode(Base):
    __tablename__ = "episodes"
    __table_args__ = (
        UniqueConstraint("series_id", "number"),
        CheckConstraint(_in("status", EPISODE_STATUSES), name="episodes_status_check"),
        CheckConstraint(_in("mode", MODES), name="episodes_mode_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    series_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("series.id"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    branch: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    intent: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    story_ir: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    budget_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, server_default="50")
    spent_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, server_default="0")
    reserved_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, server_default="0"
    )
    workflow_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str] = mapped_column(Text, nullable=False, server_default="copilot")
    # BuildState (production/episodes.py): paused, the notes of the gates, what went wrong.
    build: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")


class Shot(Base):
    __tablename__ = "shots"
    __table_args__ = (
        UniqueConstraint("episode_id", "ordinal"),
        UniqueConstraint("episode_id", "key"),
        CheckConstraint(_in("status", SHOT_STATUSES), name="shots_status_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("episodes.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(Text, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    ir_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    shot_ir: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="planned")
    approved_take_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID, _fk("takes.id", use_alter=True, name="shots_approved_take_id_fkey")
    )


class GenerationUnit(Base):
    __tablename__ = "generation_units"
    __table_args__ = (UniqueConstraint("episode_id", "key"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("episodes.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(Text, nullable=False)
    shot_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID), nullable=False)
    backend_id: Mapped[str] = mapped_column(Text, nullable=False)
    unit_ir: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reference_package: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    cache_key: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    reference_overrides: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )  # ReferenceOverride[]
    # The cache key a person launched it with; another key has to be launched again.
    launched_key: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # How its model works for it (its definition…), as a person had set it (ST-51).
    manner: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")


class Take(Base):
    """The production view of a generation (revision 2): unit, operator, repair lineage.
    The provider job (request, hash, cost, output) lives in `generations`."""

    __tablename__ = "takes"
    __table_args__ = (
        CheckConstraint(_in("operator", TAKE_OPERATORS), name="takes_operator_check"),
        Index("takes_status_idx", "status"),
        Index("takes_unit_idx", "unit_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("generation_units.id", ondelete="CASCADE"), nullable=False
    )
    parent_take_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("takes.id"))
    operator: Mapped[str] = mapped_column(Text, nullable=False, server_default="generate")
    repair_depth: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued")
    # What the quality control said, then the same corrected by the last `Calibration` (M9-05).
    raw_confidence: Mapped[float | None] = mapped_column(REAL)
    take_confidence: Mapped[float | None] = mapped_column(REAL)
    created_at: Mapped[datetime] = _created_at()
    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("generations.id"), unique=True, nullable=False
    )
    # The unit's cache key when it was made: another one now, and the take is an older version.
    cache_key: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # A repair that answers a part of the clip only: how it is put back in the clip it repairs,
    # then the whole clip (M6, ADR 0016). Without `recipe`, the clip is the generation's output.
    recipe: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    clip_asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("assets.id"))


class QcCheck(Base):
    __tablename__ = "qc_checks"
    __table_args__ = (Index("qc_checks_take_idx", "take_id"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    take_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("takes.id", ondelete="CASCADE"), nullable=False
    )
    shot_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("shots.id"))
    check_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("entities.id"))
    predicate_id: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(REAL)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    t_start_ms: Mapped[int | None] = mapped_column(Integer)
    t_end_ms: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = _created_at()


class Defect(Base):
    __tablename__ = "defects"
    __table_args__ = (
        CheckConstraint(_in("severity", SEVERITIES), name="defects_severity_check"),
        CheckConstraint(_in("origin", DEFECT_ORIGINS), name="defects_origin_check"),
        CheckConstraint(_in("status", DEFECT_STATUSES), name="defects_status_check"),
        Index("defects_take_idx", "take_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    take_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("takes.id", ondelete="CASCADE"), nullable=False
    )
    shot_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("shots.id"))
    code: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(REAL, nullable=False)
    t_start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    t_end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    origin: Mapped[str] = mapped_column(Text, nullable=False, server_default="perception")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")


class Repair(Base):
    __tablename__ = "repairs"
    __table_args__ = (
        Index("repairs_input_idx", "input_take_id"),
        Index(
            "repairs_output_idx",
            "output_take_id",
            unique=True,
            postgresql_where=text("output_take_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    defect_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID), nullable=False)
    operator: Mapped[str] = mapped_column(Text, nullable=False)
    instruction: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    input_take_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("takes.id"), nullable=False)
    output_take_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("takes.id"))
    predicted_success: Mapped[float | None] = mapped_column(REAL)
    succeeded: Mapped[bool | None] = mapped_column(Boolean)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False, server_default="0")
    created_at: Mapped[datetime] = _created_at()


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint(_in("item_type", REVIEW_ITEM_TYPES), name="reviews_item_type_check"),
        CheckConstraint(_in("verdict", VERDICTS), name="reviews_verdict_check"),
        Index("reviews_item_idx", "item_type", "item_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    item_type: Mapped[str] = mapped_column(Text, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID, nullable=False)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    note: Mapped[str | None] = mapped_column(Text)
    note_anchor: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    was_audit: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    reviewer: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()


# =================================================================== Lineage, costs, evals
class Artifact(Base):
    __tablename__ = "artifacts"

    cache_key: Mapped[str] = mapped_column(CHAR(64), primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("assets.id"))
    created_at: Mapped[datetime] = _created_at()


class ArtifactEdge(Base):
    __tablename__ = "artifact_edges"

    parent_key: Mapped[str] = mapped_column(CHAR(64), _fk("artifacts.cache_key"), primary_key=True)
    child_key: Mapped[str] = mapped_column(CHAR(64), _fk("artifacts.cache_key"), primary_key=True)


class CostLedgerEntry(Base):
    __tablename__ = "cost_ledger"
    __table_args__ = (
        CheckConstraint(_in("kind", COST_KINDS), name="cost_ledger_kind_check"),
        CheckConstraint(
            "(kind in ('reservation','adjustment')) = (reservation_id is null)",
            name="cost_ledger_reservation_link_check",
        ),
        CheckConstraint(
            "(kind = 'adjustment') = (corrects_id is not null)",
            name="cost_ledger_adjustment_link_check",
        ),
        CheckConstraint("usd >= 0 or kind = 'adjustment'", name="cost_ledger_usd_check"),
        CheckConstraint(_in("scope", COST_SCOPES), name="cost_ledger_scope_check"),
        CheckConstraint(_in("basis", COST_BASES), name="cost_ledger_basis_check"),
        Index(
            "cost_ledger_adjustment_idx",
            "corrects_id",
            "basis",
            unique=True,
            postgresql_where=text("corrects_id is not null"),
        ),
        Index("cost_ledger_generation_idx", "generation_id"),
        Index(
            "cost_ledger_closing_idx",
            "reservation_id",
            unique=True,
            postgresql_where=text("reservation_id is not null"),
        ),
        Index("cost_ledger_episode_idx", "episode_id", "kind"),
        Index("cost_ledger_created_idx", "created_at"),
        Index("cost_ledger_scope_idx", "scope", "kind", "created_at"),
        Index(
            "cost_ledger_autopilot_idx",
            "autopilot_run_id",
            postgresql_where=text("autopilot_run_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    episode_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("episodes.id"))
    take_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("takes.id"))
    # The reservation a settlement or release closes (ADR 0003); null on a reservation.
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("cost_ledger.id"))
    # Revision 2: the generation that spent it, and who pays: an episode budget, the Creative
    # Lab's daily cap, or the system; `distribution` names an episode without its budget (D-07).
    generation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID, _fk("generations.id", name="cost_ledger_generation_id_fkey")
    )
    scope: Mapped[str] = mapped_column(Text, nullable=False, server_default="episode")
    # The Autopilot run it counts on, as well as on the caps of its scope (L2-09, ADR 0012).
    autopilot_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID,
        _fk("autopilot_runs.id", ondelete="SET NULL", name="cost_ledger_autopilot_run_id_fkey"),
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    units: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    # ST-12 (ADR 0006): what the amount rests on, why it was written, the provider's id of
    # the call, and for an adjustment (signed) the settlement it corrects.
    basis: Mapped[str] = mapped_column(Text, nullable=False, server_default="estimate")
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    provider_request_id: Mapped[str | None] = mapped_column(Text)
    corrects_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("cost_ledger.id"))
    created_at: Mapped[datetime] = _created_at()


class Calibration(Base):
    """How to correct what the quality control says of a clip, learned from the decisions of a
    person (M9-05, ADR 0019). The last row is the one in force, when it is active."""

    __tablename__ = "calibrations"
    __table_args__ = (Index("calibrations_last_idx", text("created_at DESC")),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    created_at: Mapped[datetime] = _created_at()
    decisions: Mapped[int] = mapped_column(Integer, nullable=False)
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    points: Mapped[list[list[float]]] = mapped_column(JSONB, nullable=False)
    error_before: Mapped[float] = mapped_column(REAL, nullable=False)
    error_after: Mapped[float] = mapped_column(REAL, nullable=False)
    bins: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)


class IdentityFigure(Base):
    """Somebody recognised at a moment of a clip, as the embedder saw them: what the studio
    learns their face from, once a person has decided on the clip (M9-04)."""

    __tablename__ = "identity_figures"
    __table_args__ = (
        UniqueConstraint("take_id", "entity_id", "at_ms"),
        Index("identity_figures_entity_idx", "entity_id", "model"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    take_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("takes.id", ondelete="CASCADE"), nullable=False
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("entities.id", ondelete="CASCADE"), nullable=False
    )
    at_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    vector: Mapped[list[float]] = mapped_column(Vector(1024), nullable=False)
    created_at: Mapped[datetime] = _created_at()


class IdentityHead(Base):
    """What tells the characters of a universe apart, learned from kept clips (M9-04). The last
    row of a universe is the one in force, when it is active."""

    __tablename__ = "identity_heads"
    __table_args__ = (
        Index("identity_heads_last_idx", "universe_id", "model", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("universes.id", ondelete="CASCADE"), nullable=False
    )
    model: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    figures: Mapped[int] = mapped_column(Integer, nullable=False)
    measured_on: Mapped[int] = mapped_column(Integer, nullable=False)
    kept: Mapped[int] = mapped_column(Integer, nullable=False)
    weights: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    scale: Mapped[list[list[float]]] = mapped_column(JSONB, nullable=False)
    gap_before: Mapped[float] = mapped_column(REAL, nullable=False)
    gap_after: Mapped[float] = mapped_column(REAL, nullable=False)
    mistakes_before: Mapped[float] = mapped_column(REAL, nullable=False)
    mistakes_after: Mapped[float] = mapped_column(REAL, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)


class ModelEval(Base):
    __tablename__ = "model_evals"

    backend_id: Mapped[str] = mapped_column(Text, primary_key=True)
    shot_class: Mapped[str] = mapped_column(Text, primary_key=True)
    metric: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[float] = mapped_column(REAL, nullable=False)
    n: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ModelTrial(Base):
    """A video model filmed on one of the shots every model gets (M9-07, ADR 0020)."""

    __tablename__ = "model_trials"
    __table_args__ = (
        CheckConstraint(_in("status", TRIAL_STATUSES), name="model_trials_status_check"),
        CheckConstraint("(status = 'judged') = (is_right IS NOT NULL)", name="model_trials_check"),
        Index("model_trials_last_idx", "backend_id", "canary", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    backend_id: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    canary: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    shot_class: Mapped[str] = mapped_column(Text, nullable=False)
    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("generations.id"), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="filming")
    is_right: Mapped[bool | None] = mapped_column(Boolean)
    answers: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    wrong: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    judged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StudioSetting(Base):
    """What a person set for the whole studio, from the interface."""

    __tablename__ = "studio_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_by: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint(_in("role", CHAT_ROLES), name="chat_messages_role_check"),
        CheckConstraint(_in("workspace", CHAT_WORKSPACES), name="chat_messages_workspace_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    episode_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("episodes.id"))
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    selection: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created_at()
    exploration_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("explorations.id"))
    workspace: Mapped[str] = mapped_column(Text, nullable=False, server_default="production")


# ===== Distribution (ADR 0025) =====
class DistributionAccount(Base):
    """An account connected at a service that publishes. Never a token: the service keeps them."""

    __tablename__ = "distribution_accounts"
    __table_args__ = (
        CheckConstraint(_in("network", NETWORKS), name="distribution_accounts_network_check"),
        CheckConstraint(_in("state", ACCOUNT_STATES), name="distribution_accounts_state_check"),
        UniqueConstraint("provider", "external_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    network: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="connected")
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    checked_at: Mapped[datetime] = _created_at()
    created_at: Mapped[datetime] = _created_at()


class Publication(Base):
    """An exact file of an episode for one account: what is said there, when, what was confirmed
    and by whom, and what became of it."""

    __tablename__ = "publications"
    __table_args__ = (
        CheckConstraint(_in("state", PUBLICATION_STATES), name="publications_state_check"),
        CheckConstraint("round >= 1", name="publications_round_check"),
        CheckConstraint("attempt >= 1", name="publications_attempt_check"),
        CheckConstraint(
            "state in ('draft', 'cancelled') or confirmed_hash is not null",
            name="publications_check",
        ),
        UniqueConstraint("episode_id", "account_id", "file_sha256", "round"),
        Index("publications_episode_idx", "episode_id", "created_at"),
        Index("publications_state_idx", "state", "due_at"),
        Index("publications_ref_idx", "external_ref"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    episode_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("episodes.id"), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("distribution_accounts.id"), nullable=False
    )
    file_key: Mapped[str] = mapped_column(Text, nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("assets.id"), nullable=False)
    file_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    round: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    thumbnail_asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("assets.id"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    external_ref: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    problem: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    confirmed_by: Mapped[str | None] = mapped_column(Text)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_hash: Mapped[str | None] = mapped_column(CHAR(64))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _created_at()


class PublicationEvent(Base):
    """What was asked, answered and decided, only ever added to; no secret in it."""

    __tablename__ = "publication_events"
    __table_args__ = (
        CheckConstraint(_in("kind", PUBLICATION_EVENTS), name="publication_events_kind_check"),
        UniqueConstraint("provider", "external_id"),
        Index("publication_events_publication_idx", "publication_id", "id"),
        Index("publication_events_provider_idx", "provider", text("id DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    publication_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("publications.id"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str | None] = mapped_column(Text)
    external_id: Mapped[str | None] = mapped_column(Text)  # of a message: twice, it counts once
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = _created_at()


# ===== the editing table (ADR 0026) =====
class FilmEditVersion(Base):
    """A montage made by a person. Number 0: the draft on the table; the others were put in use
    and never change, the last one is the film of the episode."""

    __tablename__ = "film_edits"
    __table_args__ = (
        CheckConstraint("number >= 0", name="film_edits_number_check"),
        CheckConstraint("revision >= 1", name="film_edits_revision_check"),
        UniqueConstraint("episode_id", "number"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    episode_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("episodes.id"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # `FilmEdit`; None: the montage the studio makes by itself.
    content: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _created_at()


# ===== API (ADR 0001) =====
class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        CheckConstraint(
            "length(key) >= 1 and length(key) <= 255", name="idempotency_keys_key_check"
        ),
        Index("idempotency_keys_created_idx", "created_at"),
    )

    principal: Mapped[str] = mapped_column(Text, primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    method: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    request_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response: Mapped[Any] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _created_at()


ALL_TABLES: tuple[str, ...] = tuple(Base.metadata.tables)
