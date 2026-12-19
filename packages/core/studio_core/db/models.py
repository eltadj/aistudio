"""SQLAlchemy 2 typed models: a faithful mirror of migrations/sql/0001_initial.up.sql.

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
TAKE_OPERATORS = (
    "generate",
    "edit",
    "trim_continue",
    "redub",
    "regenerate_shot",
    "regenerate_unit",
)
SEVERITIES = ("low", "medium", "high", "blocker")
DEFECT_ORIGINS = ("perception", "human")
DEFECT_STATUSES = ("open", "repairing", "fixed", "accepted", "wontfix")
REVIEW_ITEM_TYPES = ("take", "shot", "change_set", "capsule_item", "episode")
VERDICTS = ("accept", "reject", "fix")
COST_KINDS = ("reservation", "settlement", "release")
COST_SCOPES = ("episode", "lab", "system")
CHAT_ROLES = ("user", "assistant", "tool")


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
        UniqueConstraint("universe_id", "slug"),
        CheckConstraint(_in("kind", ENTITY_KINDS), name="entities_kind_check"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description_short: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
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


class Stage(Base):
    __tablename__ = "stages"
    __table_args__ = (UniqueConstraint("location_entity_id", "version"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    location_entity_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("entities.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    scene_asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("assets.id"))
    marks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, server_default="[]")
    cameras: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    lights: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, server_default="[]")
    meters_per_unit: Mapped[Decimal] = mapped_column(Numeric, nullable=False, server_default="1")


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


class Take(Base):
    __tablename__ = "takes"
    __table_args__ = (
        CheckConstraint(_in("operator", TAKE_OPERATORS), name="takes_operator_check"),
        Index("takes_status_idx", "status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID, _fk("generation_units.id", ondelete="CASCADE"), nullable=False
    )
    parent_take_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("takes.id"))
    operator: Mapped[str] = mapped_column(Text, nullable=False, server_default="generate")
    repair_depth: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    backend_id: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    provider_job_id: Mapped[str | None] = mapped_column(Text)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False, server_default="0")
    output_asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("assets.id"))
    take_confidence: Mapped[float | None] = mapped_column(REAL)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created_at()
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class QcCheck(Base):
    __tablename__ = "qc_checks"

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
            "(kind = 'reservation') = (reservation_id is null)",
            name="cost_ledger_reservation_link_check",
        ),
        CheckConstraint("usd >= 0", name="cost_ledger_usd_check"),
        CheckConstraint(_in("scope", COST_SCOPES), name="cost_ledger_scope_check"),
        Index(
            "cost_ledger_closing_idx",
            "reservation_id",
            unique=True,
            postgresql_where=text("reservation_id is not null"),
        ),
        Index("cost_ledger_episode_idx", "episode_id", "kind"),
        Index("cost_ledger_created_idx", "created_at"),
        Index("cost_ledger_scope_idx", "scope", "kind", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    episode_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("episodes.id"))
    take_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("takes.id"))
    # The reservation a settlement or release closes (ADR 0003); null on a reservation.
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("cost_ledger.id"))
    # Revision 2 (M3-10): the generation that spent it (foreign key added with `generations`,
    # L1-01) and who pays: an episode budget, the Creative Lab's daily cap, or the system.
    generation_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    scope: Mapped[str] = mapped_column(Text, nullable=False, server_default="episode")
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    units: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    created_at: Mapped[datetime] = _created_at()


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


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (CheckConstraint(_in("role", CHAT_ROLES), name="chat_messages_role_check"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    universe_id: Mapped[uuid.UUID] = mapped_column(UUID, _fk("universes.id"), nullable=False)
    episode_id: Mapped[uuid.UUID | None] = mapped_column(UUID, _fk("episodes.id"))
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    selection: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created_at()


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
