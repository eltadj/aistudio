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

from sqlalchemy import select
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
) -> dict[uuid.UUID, PublishedCapsule]:
    """For each entity with a capsule published on the branch, the highest version not
    superseded and its manifest read back from the store (None if missing, logged)."""
    if not entity_ids:
        return {}
    e = models.Event
    rows = await session.execute(
        select(e.subject_id, e.payload)
        .where(
            e.type == "CapsuleVersionPublished",
            e.branch == branch,
            e.subject_id.in_(entity_ids),
            e.superseded_by.is_(None),
        )
        .order_by(e.seq)
    )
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
