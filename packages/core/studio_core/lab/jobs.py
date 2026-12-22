"""Cards of the jobs drawer (docs/plan.md 17.13; ST-02).

The same `JobUpdate` is pushed on the stream when a generation moves (`GenerationRunner`)
and read back by `GET /jobs` when the console connects or reconnects, so a job that ended
while the stream was cut, or before a reload, shows its real state.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.ir.lab import GenerationSpec
from studio_core.lab.orchestration import (
    character_sheet_workflow_id,
    lab_autopilot_workflow_id,
    lab_generation_workflow_id,
)
from studio_core.providers.explain import explain
from studio_core.realtime import JobStatus, JobUpdate, job_event, publish

MEDIA_LABELS = {"image": "Image", "video": "Vidéo", "audio": "Audio"}
ACTIVE_STATUSES: tuple[JobStatus, ...] = ("queued", "submitted", "running")


# The technical message of an unknown refusal stays folded on the generation's card (ST-24).
UNEXPECTED_FAILURE = (
    "Le fournisseur a donné une réponse inattendue. Relancez ; "
    "le détail technique est sur la génération."
)
BUDGET_CODES = ("budget_exceeded",)  # the studio's own words, shown as they are


def failure_reason(error: dict[str, Any] | None) -> str | None:
    """What the jobs drawer says of a failure: the creator's words and the fix (ST-10), read
    again for a failure stored before they existed (ST-26). Never a technical message."""
    if not error:
        return None
    if error.get("title"):
        return f"{error['title']} {error.get('hint') or ''}".strip()
    message = str(error.get("message") or "")
    if explained := explain(message):
        return f"{explained.title} {explained.hint}"
    if message and error.get("code") in BUDGET_CODES:
        return message
    return UNEXPECTED_FAILURE


def job_label(gen: models.Generation, exploration_title: str | None) -> str:
    n = GenerationSpec.model_validate(gen.spec).n_outputs
    label = MEDIA_LABELS.get(gen.media, gen.media) + (f" ×{n}" if n > 1 else "")
    return f"{label} · {exploration_title}" if exploration_title else label


def job_workflow(gen: models.Generation) -> str:
    """The workflow that runs a generation: what its card pauses, amends or cancels (L2-09)."""
    if gen.autopilot_run_id is not None:
        return lab_autopilot_workflow_id(gen.autopilot_run_id)
    if gen.sheet and (sheet_id := gen.sheet.get("sheet_id")):
        return character_sheet_workflow_id(sheet_id)
    return lab_generation_workflow_id(gen.id)


def job_update(
    gen: models.Generation,
    status: JobStatus,
    *,
    exploration_title: str | None = None,
    reason: str | None = None,
    done: int | None = None,
    thumbnail_asset_id: UUID | None = None,
) -> JobUpdate:
    return JobUpdate(
        id=gen.id,
        label=job_label(gen, exploration_title),
        status=status,
        done=done,
        total=GenerationSpec.model_validate(gen.spec).n_outputs,
        estimate_usd=gen.estimated_usd,
        # A failure costs nothing, unless its job was billed all the same.
        settled_usd=gen.cost_usd if status == "completed" or gen.cost_usd else None,
        reason=reason,
        thumbnail_asset_id=thumbnail_asset_id,
        created_at=gen.created_at,
        workflow_id=job_workflow(gen),
        group=(gen.sheet or {}).get("label"),
    )


async def exploration_title(s: AsyncSession, gen: models.Generation) -> str | None:
    if gen.exploration_id is None:
        return None
    return await s.scalar(
        select(models.Exploration.title).where(models.Exploration.id == gen.exploration_id)
    )


async def announce(s: AsyncSession, generations: Sequence[models.Generation]) -> None:
    """Put generations that wait their turn in the drawer as soon as they are launched (L2-09):
    a set shows all it has left, and is paused as one. Sent when `s` commits."""
    for gen in generations:
        title = await exploration_title(s, gen)
        await publish(
            s, job_event(gen.universe_id, job_update(gen, "queued", exploration_title=title))
        )


async def first_output_thumbnail(s: AsyncSession, generation_id: UUID) -> UUID | None:
    """The card's picture: the first output's thumbnail, else the output itself."""
    thumbs = await _thumbnails(s, [generation_id])
    return thumbs.get(generation_id)


async def _thumbnails(s: AsyncSession, generation_ids: Sequence[UUID]) -> dict[UUID, UUID]:
    if not generation_ids:
        return {}
    o = models.GenerationOutput
    first = (
        select(o.generation_id, func.min(o.index).label("index"))
        .where(o.generation_id.in_(generation_ids))
        .group_by(o.generation_id)
        .subquery()
    )
    rows = await s.execute(
        select(o.generation_id, o.asset_id, models.Asset.meta)
        .join(first, (first.c.generation_id == o.generation_id) & (first.c.index == o.index))
        .join(models.Asset, models.Asset.id == o.asset_id)
    )
    out: dict[UUID, UUID] = {}
    for generation_id, asset_id, meta in rows.all():
        raw = (meta or {}).get("thumbnail_asset_id")
        out[generation_id] = UUID(raw) if raw else asset_id
    return out


async def recent_jobs(
    s: AsyncSession,
    universe_id: UUID | None,
    *,
    recent: timedelta,
    limit: int,
    now: datetime | None = None,
) -> list[JobUpdate]:
    """Generations still running, and those that started within `recent`, newest first."""
    g = models.Generation
    since = (now or datetime.now(UTC)) - recent
    stmt = (
        select(g)
        .where(or_(g.status.in_(ACTIVE_STATUSES), g.created_at >= since))
        .order_by(g.created_at.desc(), g.id.desc())
        .limit(limit)
    )
    if universe_id is not None:
        stmt = stmt.where(g.universe_id == universe_id)
    gens = list(await s.scalars(stmt))
    if not gens:
        return []
    ids = [gen.id for gen in gens]
    o = models.GenerationOutput
    count_rows = await s.execute(
        select(o.generation_id, func.count())
        .where(o.generation_id.in_(ids))
        .group_by(o.generation_id)
    )
    counts: dict[UUID, int] = {gid: int(n) for gid, n in count_rows.all()}
    exploration_ids = {gen.exploration_id for gen in gens if gen.exploration_id is not None}
    titles: dict[UUID, str] = {}
    if exploration_ids:
        e = models.Exploration
        title_rows = await s.execute(select(e.id, e.title).where(e.id.in_(exploration_ids)))
        titles = {eid: title for eid, title in title_rows.all()}
    thumbs = await _thumbnails(s, [gen.id for gen in gens if gen.status == "completed"])
    out: list[JobUpdate] = []
    for gen in gens:
        status: JobStatus = gen.status  # type: ignore[assignment]
        out.append(
            job_update(
                gen,
                status,
                exploration_title=titles.get(gen.exploration_id) if gen.exploration_id else None,
                reason=failure_reason(gen.error),
                done=counts.get(gen.id, 0),
                thumbnail_asset_id=thumbs.get(gen.id),
            )
        )
    return out
