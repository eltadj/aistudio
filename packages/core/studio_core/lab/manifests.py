"""Capsule versions in force (docs/plan.md 9 and 11, revision 2; ticket L1-11).

A capsule version is canon once its `CapsuleVersionPublished` event is on a branch; its
manifest, a content-addressed JSON asset, lists the items and anchors of that version. The
Lab's reference planner reads a canonical entity's references from that manifest, not from
whatever was approved since.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.db import models
from studio_core.ir import CapsuleManifest
from studio_core.ledger.store import MAIN
from studio_core.logging import get_logger

log = get_logger("lab.manifests")


@dataclass(frozen=True, slots=True)
class PublishedCapsule:
    """The capsule version in force for an entity on a branch, with its manifest."""

    version: int
    manifest_sha256: str
    manifest: CapsuleManifest | None


async def read_manifest(assets: AssetService, sha256: str) -> CapsuleManifest | None:
    """The manifest stored under `sha256`, or None when the store does not hold it."""
    asset = await assets.by_sha256(sha256)
    if asset is None:
        return None
    raw = await assets.store.get_bytes(asset.storage_key)
    return CapsuleManifest.model_validate(json.loads(raw))


async def published_capsules(
    session: AsyncSession,
    assets: AssetService,
    entity_ids: Sequence[uuid.UUID],
    *,
    branch: str = MAIN,
    story_pos: int | None = None,
) -> dict[uuid.UUID, PublishedCapsule]:
    """For each entity with a capsule published on the branch, the version in force and its
    manifest read back from the store (None if missing, logged).

    At a `story_pos`, that is the last one published at or before it: a version published for
    episode 20 changes nothing in episode 19. Without one (the Lab), the highest version."""
    if not entity_ids:
        return {}
    e, b = models.Event, models.Branch
    stmt = (
        select(e.subject_id, e.payload)
        .join(b, and_(b.universe_id == e.universe_id, b.name == branch))
        .where(
            e.type == "CapsuleVersionPublished",
            # An episode branch sees its own events and main as it was when it opened.
            or_(e.branch == branch, and_(e.branch == MAIN, e.seq <= b.base_seq)),
            e.subject_id.in_(entity_ids),
            e.superseded_by.is_(None),
        )
    )
    if story_pos is not None:
        stmt = stmt.where(e.story_pos <= story_pos)
    rows = await session.execute(stmt.order_by(e.seq))
    latest: dict[uuid.UUID, tuple[int, str]] = {}
    for subject, payload in rows.all():
        version = int(payload["version"])
        if subject is not None and version >= latest.get(subject, (0, ""))[0]:
            latest[subject] = (version, str(payload["manifest_sha256"]))
    out: dict[uuid.UUID, PublishedCapsule] = {}
    for entity_id, (version, sha256) in latest.items():
        manifest = await read_manifest(assets, sha256)
        if manifest is None:
            log.warning("capsule_manifest_missing", entity_id=str(entity_id), sha256=sha256)
        out[entity_id] = PublishedCapsule(version, sha256, manifest)
    return out
