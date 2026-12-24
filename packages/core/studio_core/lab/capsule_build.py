"""The capsule of an entity, built from its references (docs/plan.md 17.7, steps 10 and 12).

`CapsuleBuilder.build` answers three questions about an entity's references:

- coverage: the checklist of its kind (config/capsules.yaml), on approved items only, with
  the cells still missing when a line counts the cells of a sheet set;
- coherence: the identity score of every live image reference (cosine similarity of its
  embedding to the centroid of the approved anchors, else of the candidate anchors), flagged
  under `identity_threshold`; embeddings are paid (GPU) and reserved through BudgetGuard;
- the manifest: the `CapsuleManifest` of the next version (approved items only), stored as a
  content-addressed JSON asset. A preview, not canon: only the change set of step 13 publishes
  a version. The same approved items give the same bytes, hence the same SHA-256.

`promote` turns Lab outputs into candidate references (step 10): the role comes from the
sheet set that made the output, its metadata and tags come along.
"""

from __future__ import annotations

import json
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import Actor, AssetService, CapsuleService, ImageEmbedder, ReferenceIndex
from studio_core.assets.index import yaw_distance
from studio_core.config import (
    CapsuleCheck,
    CapsulesConfig,
    EmbeddingConfig,
    LabPresetsConfig,
)
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir import CapsuleManifest, EntityRef, ReferenceAttrs, ReferenceItem, RefRole
from studio_core.lab.generations import merge_attrs, split_attrs
from studio_core.lab.motion import check_motion
from studio_core.lab.sheets import SheetCell, SheetSetRequest, expand_set, sheet_sets
from studio_core.logging import get_logger
from studio_core.providers.budget import BudgetGuard, Estimate

log = get_logger("lab.capsule")

# Capsule role → role of the reference in a generation request. Negative references
# ("never like this") are not part of a manifest.
REF_ROLES: dict[str, RefRole] = {
    "anchor": RefRole.IDENTITY,
    "view": RefRole.IDENTITY,
    "expression": RefRole.IDENTITY,
    "outfit": RefRole.OUTFIT,
    "detail": RefRole.DETAIL,
    "motion": RefRole.MOTION,
    "voice": RefRole.VOICE,
    "style": RefRole.STYLE,
    "plate": RefRole.LOCATION_PLATE,
}
EMBEDDING_UNIT = "image"
LIVE = ("candidate", "approved")


# ------------------------------------------------------------------ coverage
@dataclass(frozen=True)
class Slot:
    """A cell of the sheet set a checklist line counts, and the reference covering it."""

    key: str
    label: str
    covered_by: uuid.UUID | None


@dataclass(frozen=True)
class CheckResult:
    key: str
    label: str
    required: bool
    needed: int
    covered: int
    sheet_set: str | None
    slots: list[Slot]

    @property
    def ok(self) -> bool:
        return self.covered >= self.needed

    @property
    def missing(self) -> list[Slot]:
        return [s for s in self.slots if s.covered_by is None]


def _covers(item: models.CapsuleItem, cell: SheetCell, check: CapsuleCheck, tolerance: int) -> bool:
    if check.match == "view_yaw":
        if item.role != check.role and not item.is_anchor:
            return False
        yaw = cell.attrs.view_yaw
        return (
            yaw is not None
            and item.view_yaw is not None
            and yaw_distance(item.view_yaw, yaw) <= tolerance
        )
    if item.role != check.role:
        return False
    wanted = getattr(cell.attrs, check.match or "", None)
    got = (item.attrs or {}).get(check.match or "")
    return bool(wanted) and isinstance(got, str) and got.casefold() == str(wanted).casefold()


def _made_for(item: models.CapsuleItem) -> str:
    """The sheet set an item was made for ("views"), else nothing."""
    return str((item.attrs or {}).get("preset") or "").partition(".")[0]


def check_coverage(
    checks: Sequence[CapsuleCheck],
    cells: dict[str, list[SheetCell]],
    approved: Sequence[models.CapsuleItem],
    *,
    tolerance: int,
) -> list[CheckResult]:
    """The checklist on approved items (pure: `cells` are the sheet sets the lines name)."""
    results = []
    for check in checks:
        if check.anchor:
            count = sum(1 for i in approved if i.is_anchor)
            results.append(
                CheckResult(check.key, check.label, check.required, check.min or 1, count, None, [])
            )
            continue
        if check.sheet_set is None:
            count = sum(1 for i in approved if i.role == check.role)
            results.append(
                CheckResult(check.key, check.label, check.required, check.min or 1, count, None, [])
            )
            continue
        slots = []
        # An image made for a line of its own fills that one: somebody drawn in a set is not one
        # of the plain views that show their shape (ST-41).
        others = cells.keys() - {check.sheet_set}
        offered = [i for i in approved if _made_for(i) not in others]
        for cell in cells[check.sheet_set]:
            by = next((i.id for i in offered if _covers(i, cell, check, tolerance)), None)
            slots.append(Slot(cell.key, cell.label, by))
        covered = sum(1 for s in slots if s.covered_by is not None)
        needed = min(check.min or len(slots), len(slots))
        results.append(
            CheckResult(
                check.key, check.label, check.required, needed, covered, check.sheet_set, slots
            )
        )
    return results


# ------------------------------------------------------------------ coherence
@dataclass(frozen=True)
class ItemScore:
    item_id: uuid.UUID
    identity: float
    below: bool


@dataclass(frozen=True)
class Coherence:
    """`model` is None when no embedder is configured: coherence is then unknown."""

    model: str | None
    threshold: float
    reference: Literal["anchors", "candidate_anchors"] | None
    compared_with: list[uuid.UUID]  # the items measured against (or that would be)
    scores: list[ItemScore]


def _unit(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector] if norm else list(vector)


def identity_scores(
    items: Sequence[models.CapsuleItem], references: Sequence[models.CapsuleItem], threshold: float
) -> list[ItemScore]:
    """Cosine similarity of each embedded item to the centroid of the references."""
    vectors = [
        _unit([float(x) for x in r.embedding]) for r in references if r.embedding is not None
    ]
    if not vectors:
        return []
    centroid = _unit([sum(column) / len(vectors) for column in zip(*vectors, strict=True)])
    scores = []
    for item in items:
        if item.embedding is None:
            continue
        value = sum(
            a * b for a, b in zip(_unit([float(x) for x in item.embedding]), centroid, strict=True)
        )
        value = round(value, 4)
        scores.append(ItemScore(item.id, value, value < threshold))
    return scores


# ------------------------------------------------------------------ manifest
def manifest_bytes(manifest: CapsuleManifest) -> bytes:
    """Canonical JSON: sorted keys, no spaces, so equal manifests have equal hashes."""
    return json.dumps(
        manifest.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def reference_label(name: str, item: models.CapsuleItem, presets: LabPresetsConfig) -> str:
    """The words a generation request gives this reference ("Arthur, left profile")."""
    attrs = item.attrs or {}
    if item.is_anchor:
        return name
    if item.view_yaw is not None:
        camera = next((c for c in presets.camera.values() if c.yaw == item.view_yaw), None)
        return f"{name}, {camera.prompt if camera else f'view at {item.view_yaw} degrees'}"
    if item.role == "expression" and attrs.get("expression"):
        return f"{name}, {attrs['expression']} expression"
    if attrs.get("pose"):
        return f"{name}, {attrs['pose']} pose"
    if item.outfit_slug:
        return f"{name}, outfit {item.outfit_slug}"
    preset = attrs.get("preset")
    if isinstance(preset, str) and "." in preset:
        set_key, cell_key = preset.split(".", 1)
        for sets in presets.sheets.values():
            cell = (
                next(
                    (c for c in sets[set_key].cells if c.key == cell_key and c.prompt),
                    None,
                )
                if set_key in sets
                else None
            )
            if cell is not None:
                return f"{name}, {cell.prompt}"
    if item.role == "detail" and item.tags:  # a named fixed element of a place (ST-20)
        return f"{name}, {item.tags[0]}"
    return f"{name}, {item.role}"


# ------------------------------------------------------------------ the build
@dataclass(frozen=True)
class CapsuleBuild:
    entity: models.Entity
    manifest: CapsuleManifest
    manifest_asset: models.Asset
    checks: list[CheckResult]
    coherence: Coherence
    embedded: int
    cost_usd: Decimal

    @property
    def complete(self) -> bool:
        """Every required line of the checklist is met."""
        return all(c.ok for c in self.checks if c.required)


class CapsuleBuilder:
    def __init__(
        self,
        session: AsyncSession,
        *,
        assets: AssetService,
        presets: LabPresetsConfig,
        capsules: CapsulesConfig,
        embedding: EmbeddingConfig,
        embedder: ImageEmbedder | None,
        budget: BudgetGuard,
        confirm_above_usd: Decimal | float,
    ) -> None:
        self.session = session
        self.assets = assets
        self.presets = presets
        self.capsules = capsules
        self.embedding = embedding
        self.embedder = embedder
        self.budget = budget
        self.confirm_above_usd = confirm_above_usd

    async def _entity(self, entity_id: uuid.UUID) -> models.Entity:
        entity = await self.session.get(models.Entity, entity_id)
        if entity is None:
            raise NotFound(f"entity {entity_id} not found", entity_id=str(entity_id))
        return entity

    async def _live(self, entity_id: uuid.UUID) -> list[tuple[models.CapsuleItem, models.Asset]]:
        ci = models.CapsuleItem
        rows = await self.session.execute(
            select(ci, models.Asset)
            .join(models.Asset, models.Asset.id == ci.asset_id)
            .where(ci.entity_id == entity_id, ci.status.in_(LIVE))
            .order_by(ci.created_at, ci.id)
        )
        return [(item, asset) for item, asset in rows.tuples()]

    async def _pending(self, entity_id: uuid.UUID) -> int:
        """Live image references without a vector of the configured embedder."""
        assert self.embedder is not None
        ci, asset = models.CapsuleItem, models.Asset
        count = await self.session.scalar(
            select(func.count())
            .select_from(ci)
            .join(asset, asset.id == ci.asset_id)
            .where(
                ci.entity_id == entity_id,
                ci.status.in_(LIVE),
                ci.role.in_(self.embedding.roles),
                asset.kind == "image",
                (ci.embedding.is_(None)) | (ci.embedding_model != self.embedder.model),
            )
        )
        return int(count or 0)

    async def estimate_usd(self, entity_id: uuid.UUID) -> Decimal:
        """What scoring the entity's references would reserve now (0 when all are embedded)."""
        if self.embedder is None:
            return Decimal(0)
        return Decimal(str(self.embedder.usd_per_image)) * await self._pending(entity_id)

    async def estimate(self, entity_id: uuid.UUID) -> tuple[int, Estimate]:
        """References a build would embed, and what that reserves against the Lab caps."""
        await self._entity(entity_id)
        pending = 0 if self.embedder is None else await self._pending(entity_id)
        usd = await self.estimate_usd(entity_id)
        estimate = await self.budget.estimate_usd(
            usd, confirm_above_usd=self.confirm_above_usd, scope="lab"
        )
        return pending, estimate

    async def _embed(self, entity_id: uuid.UUID, confirm_usd: float | None) -> tuple[int, Decimal]:
        assert self.embedder is not None
        pending = await self._pending(entity_id)
        if pending == 0:
            return 0, Decimal(0)
        price = Decimal(str(self.embedder.usd_per_image))
        estimate = await self.budget.estimate_usd(
            price * pending, confirm_above_usd=self.confirm_above_usd, scope="lab"
        )
        estimate.check_confirmation(confirm_usd)
        embedder = self.embedder
        async with self.budget.spend(
            provider=embedder.model,
            usd=price * pending,
            units=pending,
            unit=EMBEDDING_UNIT,
            scope="lab",
        ) as spend:
            done = await ReferenceIndex(self.session).embed_pending(
                embedder,
                self.assets.store,
                roles=self.embedding.roles,
                entity_id=entity_id,
                batch_size=self.embedding.batch_size,
                limit=pending,
            )
            spend.record(price * done, units=done)
        return done, price * done

    async def _next_version(self, entity_id: uuid.UUID) -> int:
        e = models.Event
        latest = await self.session.scalar(
            select(func.max(e.payload["version"].as_integer())).where(
                e.type == "CapsuleVersionPublished",
                e.payload["entity_id"].as_string() == str(entity_id),
            )
        )
        return int(latest or 0) + 1

    def _cells(self, kind: str) -> dict[str, list[SheetCell]]:
        cells = {}
        for check in self.capsules.checklists.get(kind, []):
            if check.sheet_set and check.sheet_set in sheet_sets(self.presets, kind):
                request = SheetSetRequest(set=check.sheet_set)
                cells[check.sheet_set] = expand_set(self.presets, kind, request).cells
        return cells

    async def build(
        self, entity_id: uuid.UUID, *, confirm_usd: float | None = None, embed: bool = True
    ) -> CapsuleBuild:
        """`embed=False` scores with the vectors already stored and spends nothing (step 13
        reads the manifest this way)."""
        entity = await self._entity(entity_id)
        embedded, cost = (0, Decimal(0))
        if self.embedder is not None and embed:
            embedded, cost = await self._embed(entity_id, confirm_usd)
        live = await self._live(entity_id)
        approved = [(i, a) for i, a in live if i.status == "approved"]

        checks = check_coverage(
            self.capsules.checklists.get(entity.kind, []),
            self._cells(entity.kind),
            [i for i, _ in approved],
            tolerance=self.capsules.yaw_tolerance_deg,
        )

        reference: Literal["anchors", "candidate_anchors"] | None = None
        scores: list[ItemScore] = []
        compared: list[models.CapsuleItem] = []
        if self.embedder is None:
            # No score without an embedder; the panel still says which images would be used.
            images = [i for i, a in live if a.kind == "image"]
            compared = [i for i in images if i.is_anchor and i.status == "approved"]
            reference = "anchors" if compared else None
            if not compared:
                compared = [i for i in images if i.role == "anchor" or i.is_anchor]
                reference = "candidate_anchors" if compared else None
        else:
            model = self.embedder.model
            embedded_items = [
                i for i, a in live if a.kind == "image" and i.embedding_model == model
            ]
            anchors = [i for i in embedded_items if i.is_anchor and i.status == "approved"]
            if anchors:
                reference = "anchors"
            else:
                anchors = [i for i in embedded_items if i.role == "anchor" or i.is_anchor]
                reference = "candidate_anchors" if anchors else None
            scores = identity_scores(embedded_items, anchors, self.capsules.identity_threshold)
            compared = anchors
        coherence = Coherence(
            model=self.embedder.model if self.embedder is not None else None,
            threshold=self.capsules.identity_threshold,
            reference=reference,
            compared_with=[i.id for i in compared],
            scores=scores,
        )

        ref = EntityRef(entity_id=entity.id, slug=entity.slug)
        items = [
            ReferenceItem(
                asset_id=a.id,
                sha256=a.sha256,
                media=a.kind,
                role=REF_ROLES[i.role],
                entity=ref,
                label=reference_label(entity.name, i, self.presets),
                reason=f"capsule item {i.id} ({i.role}{', anchor' if i.is_anchor else ''})",
            )
            for i, a in approved
            if i.role in REF_ROLES and a.kind in ("image", "video", "audio")
        ]
        voice = next((i for i, _ in approved if i.role == "voice"), None)
        manifest = CapsuleManifest(
            entity=ref,
            version=await self._next_version(entity_id),
            items=items,
            anchors=[a.id for i, a in approved if i.is_anchor],
            voice_asset_id=voice.asset_id if voice else None,
            voice_settings=(voice.attrs or {}).get("voice_settings", {}) if voice else {},
            embedding_model=self.embedder.model if self.embedder is not None else None,
        )
        stored = await self.assets.put(
            manifest_bytes(manifest),
            mime="application/json",
            kind="json",
            meta={"capsule_manifest": {"entity_id": str(entity.id), "version": manifest.version}},
            analyze=False,
        )
        result = CapsuleBuild(
            entity=entity,
            manifest=manifest,
            manifest_asset=stored.asset,
            checks=checks,
            coherence=coherence,
            embedded=embedded,
            cost_usd=cost,
        )
        log.info(
            "capsule.built",
            entity=entity.slug,
            version=manifest.version,
            items=len(items),
            complete=result.complete,
            flagged=sum(1 for s in scores if s.below),
            sha256=stored.asset.sha256,
        )
        return result


# ------------------------------------------------------------------ promotion
class PromotionService:
    """Lab outputs → candidate references of an entity (step 10)."""

    def __init__(self, session: AsyncSession, presets: LabPresetsConfig) -> None:
        self.session = session
        self.presets = presets

    async def promote(
        self,
        output_id: uuid.UUID,
        *,
        actor: Actor,
        entity_id: uuid.UUID | None = None,
        role: str | None = None,
        attrs: ReferenceAttrs | None = None,
        outfit_slug: str | None = None,
        approve: bool = False,
    ) -> models.CapsuleItem:
        """`approve`: « Ajouter aux références » (ST-19), a person adds and approves in one
        gesture; an image already proposed in that role is approved rather than refused."""
        o, g = models.GenerationOutput, models.Generation
        row = (
            await self.session.execute(
                select(o, g).join(g, g.id == o.generation_id).where(o.id == output_id)
            )
        ).one_or_none()
        if row is None:
            raise NotFound(f"output {output_id} not found", output_id=str(output_id))
        output, generation = row
        if generation.exploration_id is None:
            raise InvalidInput("only an output of the Lab becomes a reference here")
        exploration = await self.session.get(models.Exploration, generation.exploration_id)
        assert exploration is not None  # foreign key
        target = entity_id or exploration.entity_id
        if target is None:
            raise InvalidInput(
                "this exploration works on no entity: say which entity", field="entity_id"
            )
        entity = await self.session.get(models.Entity, target)
        if entity is None or entity.universe_id != generation.universe_id:
            raise InvalidInput("the entity is not of this output's universe", field="entity_id")
        if output.state == "rejected":
            raise InvalidInput("a rejected output cannot become a reference", field="output_id")
        c = models.SheetChoice
        choice = await self.session.scalar(
            select(c).where(c.output_id == output.id).order_by(c.chosen_at.desc()).limit(1)
        )
        if choice is None and len((generation.sheet or {}).get("cells", [])) > 1:
            raise InvalidInput(
                "this image comes from an old sheet made in one call: keep it for a cell of "
                "the sheet first, once you have checked it shows that cell only",
                field="output_id",
                code_hint="old_sheet",
            )
        if role is None:
            sheet = generation.sheet or {}
            set_key = choice.set_key if choice is not None else str(sheet.get("set", ""))
            preset = sheet_sets(self.presets, entity.kind).get(set_key)
            if preset is None:
                raise InvalidInput(
                    "this output comes from no sheet: say which role it takes", field="role"
                )
            role = preset.role
        merged: dict[str, Any] = (
            merge_attrs(output.attrs or {}, attrs)
            if attrs is not None
            else dict(output.attrs or {})
        )
        known, _ = split_attrs(merged)
        clean = known.model_dump(mode="json", exclude_none=True, exclude={"ir_version"})
        capsules = CapsuleService(self.session)
        if approve and (existing := await capsules.live(entity.id, output.asset_id, role)):
            if output.state == "new":
                output.state = "kept"
            return await capsules.approve_in_place(existing, actor=actor)
        if role == "motion":
            asset = await self.session.get(models.Asset, output.asset_id)
            assert asset is not None  # foreign key
            check_motion(asset, self.presets.motion)
        item = await capsules.add(
            entity.id,
            output.asset_id,
            role=role,
            actor=actor,
            tags=output.tags,
            view_yaw=known.view_yaw,
            outfit_slug=outfit_slug,
            source_output_id=output.id,
            attrs=clean,
        )
        if output.state == "new":
            output.state = "kept"
        if approve:
            item = await capsules.approve_in_place(item, actor=actor)
        return item

    async def promote_many(
        self, entity_id: uuid.UUID, output_ids: Sequence[uuid.UUID], *, actor: Actor
    ) -> list[models.CapsuleItem]:
        """All or nothing, each with the role of its sheet set."""
        if len(set(output_ids)) != len(output_ids):
            raise InvalidInput("an output is named twice", field="output_ids")
        return [
            await self.promote(output_id, actor=actor, entity_id=entity_id)
            for output_id in output_ids
        ]
