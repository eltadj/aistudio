"""Canon entry of a draft (docs/plan.md 17.7, steps 13 and 14; ticket L1-10).

`CanonEntryService.propose` turns a draft and its capsule into a change set on a branch:

- `EntityCreated` on the draft's own id (kind, slug, name, logline, the profile's core and
  palette), so mentions and references keep pointing at it;
- one `SurfaceAttributeSet` per surface attribute of the profile (default outfit, hair…);
- `CapsuleVersionPublished` with the manifest of the approved references (the build of
  step 12, scored with the vectors already stored: nothing is paid here).

An outfit made for a character (`brief.wearer_id`, L2-02) also gives them its images: their
capsule gets a new version, in force from the story time chosen; before it, the earlier version
still serves. With `wear`, they put the outfit on at that time (`OutfitChanged`).

The change set is held for a person's approval whoever proposes it (hard rule 11): the
existing approval route applies it, and the ledger then makes the entity `canonical` on main,
`approved` on an episode branch. Proposing moves the draft to `candidate`; a rejection
brings it back to `draft`. Missing references of the checklist do not block the entry: the
person sees them and may accept them (step 12).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import Actor, AssetService, CapsuleService
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir import CapsuleManifest, EntityProfile
from studio_core.ir.base import StoryTime
from studio_core.lab.capsule_build import CapsuleBuilder
from studio_core.lab.drafts import DRAFT_SLUG_PREFIX
from studio_core.lab.manifests import read_manifest
from studio_core.lab.wardrobe import wearer_of
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import (
    CapsuleVersionPublished,
    EntityCreated,
    EventOp,
    OutfitChanged,
    SurfaceAttributeSet,
)
from studio_core.ledger.lint.base import CanonLinter, LintFinding
from studio_core.ledger.projections import Projector
from studio_core.logging import get_logger

log = get_logger("lab.canon_entry")

# Change sets still waiting for a decision: a new proposal would only repeat them.
PENDING = ("proposed", "awaiting_approval", "approved")
# Lint rule of the checklist lines a proposal leaves out (they do not block the entry).
CAPSULE_COVERAGE = "capsule.coverage"


@dataclass(frozen=True)
class CanonEntry:
    change_set: models.ChangeSet
    manifest: CapsuleManifest | None  # None when the manifest asset cannot be read back
    manifest_asset: models.Asset | None
    gaps: list[str]  # labels of the required checklist lines still missing (accepted)
    wearer: models.Entity | None = None  # an outfit's: who gets it in their capsule
    wearer_version: int | None = None  # the capsule version the change set gives them


def entry_ops(
    entity: models.Entity,
    profile: EntityProfile,
    *,
    story_pos: int,
    version: int,
    manifest_sha256: str,
) -> list[EventOp]:
    """The events that bring a draft into the canon, in the order they apply."""
    core: dict[str, Any] = dict(profile.core)
    if profile.palette:
        core["palette"] = list(profile.palette)
    source = f"lab:{entity.slug}"
    ops = [
        EventOp(
            subject_id=entity.id,
            story_pos=story_pos,
            source_ref=source,
            event=EntityCreated(
                kind=entity.kind,
                slug=entity.slug,
                name=entity.name,
                description_short=profile.logline or entity.description_short,
                core=core,
            ),
        )
    ]
    ops += [
        EventOp(
            subject_id=entity.id,
            story_pos=story_pos,
            source_ref=source,
            event=SurfaceAttributeSet(attr=attr, value=value),
        )
        for attr, value in sorted(profile.surface.items())
        if value.strip()
    ]
    ops.append(
        EventOp(
            story_pos=story_pos,
            source_ref=source,
            event=CapsuleVersionPublished(
                entity_id=entity.id, version=version, manifest_sha256=manifest_sha256
            ),
        )
    )
    return ops


class CanonEntryService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        builder: CapsuleBuilder,
        assets: AssetService,
        linter: CanonLinter | None = None,
    ) -> None:
        self.session = session
        self.builder = builder
        self.assets = assets
        self.linter = linter

    async def _entity(self, entity_id: UUID) -> models.Entity:
        entity = await self.session.get(models.Entity, entity_id)
        if entity is None:
            raise NotFound(f"entity {entity_id} does not exist", entity_id=str(entity_id))
        return entity

    async def latest(self, entity_id: UUID) -> models.ChangeSet | None:
        """The last change set that brings this entity into the canon, whatever its status."""
        entity = await self._entity(entity_id)
        cs = models.ChangeSet
        marker = [{"subject_id": str(entity.id), "event": {"type": "EntityCreated"}}]
        return await self.session.scalar(
            select(cs)
            .where(cs.universe_id == entity.universe_id, cs.ops.contains(marker))
            .order_by(cs.created_at.desc(), cs.id.desc())
            .limit(1)
        )

    async def _dress(
        self,
        outfit: models.Entity,
        wearer: models.Entity,
        *,
        branch: str,
        story_pos: int,
        wear: bool,
    ) -> list[EventOp]:
        """The outfit's approved images join the wearer's references under its slug; when the
        wearer is in the canon, the events that put them in force from `story_pos`. A wearer
        still in the Lab gets them now, and enters the canon with them."""
        if wearer.lifecycle == "candidate":
            raise InvalidStateTransition(
                f"{wearer.name} waits for a decision: approve or reject their canon entry first",
                lifecycle=wearer.lifecycle,
            )
        in_canon = wearer.lifecycle in ("canonical", "approved")
        if in_canon:
            state = await Projector(self.session).entity_state(
                wearer.universe_id, wearer.id, at=story_pos, branch=branch
            )
            if not state.exists:
                raise InvalidInput(
                    f"{wearer.name} is not in the story yet at "
                    f"episode {StoryTime.from_pos(story_pos).episode}",
                    field="at",
                )
        capsules = CapsuleService(self.session)
        for item in await capsules.items(outfit.id, statuses=("approved",)):
            asset = await self.session.get(models.Asset, item.asset_id)
            if asset is None or asset.kind != "image":
                continue
            role = "detail" if item.role == "detail" else "outfit"
            await capsules.share(item, wearer.id, role=role, outfit_slug=outfit.slug)
        if not in_canon:
            return []
        build = await self.builder.build(wearer.id, embed=False)
        source = f"lab:{outfit.slug}"
        ops = [
            EventOp(
                story_pos=story_pos,
                source_ref=source,
                event=CapsuleVersionPublished(
                    entity_id=wearer.id,
                    version=build.manifest.version,
                    manifest_sha256=build.manifest_asset.sha256,
                ),
            )
        ]
        if wear:
            ops.append(
                EventOp(
                    subject_id=wearer.id,
                    story_pos=story_pos,
                    source_ref=source,
                    event=OutfitChanged(outfit_slug=outfit.slug),
                )
            )
        return ops

    async def read(self, change_set: models.ChangeSet) -> CanonEntry:
        """The entry a change set proposes, with its manifest read back from the store."""
        ops = ChangeSetService.ops_of(change_set)
        created = {op.subject_id for op in ops if isinstance(op.event, EntityCreated)}
        capsules = [op.event for op in ops if isinstance(op.event, CapsuleVersionPublished)]
        published = next((c for c in capsules if c.entity_id in created), None)
        worn = next((c for c in capsules if c.entity_id not in created), None)
        manifest: CapsuleManifest | None = None
        asset: models.Asset | None = None
        if published is not None:
            asset = await self.assets.by_sha256(published.manifest_sha256)
            manifest = await read_manifest(self.assets, published.manifest_sha256)
        report = ChangeSetService.report_of(change_set)
        gaps = [f.evidence for f in report.lint if f.rule_id == CAPSULE_COVERAGE]
        return CanonEntry(
            change_set=change_set,
            manifest=manifest,
            manifest_asset=asset,
            gaps=gaps,
            wearer=await self._entity(worn.entity_id) if worn is not None else None,
            wearer_version=worn.version if worn is not None else None,
        )

    async def propose(
        self, entity_id: UUID, *, branch: str, story_pos: int, actor: Actor, wear: bool = False
    ) -> CanonEntry:
        """Step 13: the change set that brings the draft into the canon, held for approval.

        Idempotent while a proposal is pending: the pending one is returned."""
        entity = await self._entity(entity_id)
        if entity.lifecycle == "candidate":
            pending = await self.latest(entity_id)
            if pending is not None and pending.status in PENDING:
                return await self.read(pending)
        if entity.lifecycle != "draft":
            raise InvalidStateTransition(
                f"{entity.name} is {entity.lifecycle}: only a draft enters the canon",
                lifecycle=entity.lifecycle,
            )
        if entity.slug.startswith(DRAFT_SLUG_PREFIX):
            raise InvalidInput(
                f"{entity.name} still has a provisional slug ({entity.slug}): name it first",
                field="slug",
            )
        rev = models.EntityProfile
        row = await self.session.scalar(
            select(rev).where(rev.entity_id == entity.id).order_by(rev.revision.desc()).limit(1)
        )
        if row is None:
            raise InvalidInput(f"{entity.name} has no profile yet")
        profile = EntityProfile.model_validate(row.profile)

        build = await self.builder.build(entity.id, embed=False)
        if not build.manifest.items:
            raise InvalidInput(
                f"{entity.name} has no approved reference: its capsule would be empty",
                field="capsule",
            )
        gaps = [c.label for c in build.checks if c.required and not c.ok]
        ops = entry_ops(
            entity,
            profile,
            story_pos=story_pos,
            version=build.manifest.version,
            manifest_sha256=build.manifest_asset.sha256,
        )
        summary = f"Canon entry of {entity.name} (capsule v{build.manifest.version})"
        wearer = await wearer_of(self.session, entity)
        if wearer is not None and wearer.lifecycle != "archived":
            ops += await self._dress(entity, wearer, branch=branch, story_pos=story_pos, wear=wear)
            summary += f", worn by {wearer.name}"
        service = ChangeSetService(self.session, self.linter)
        cs = await service.propose(
            entity.universe_id,
            branch,
            ops,
            author_kind="human" if actor.is_human else "agent",
            author=actor.reviewer,
            summary=summary,
            auto_apply=False,
            hold=True,
        )
        # The checklist lines left out travel with the proposal, as low lint findings.
        if gaps:
            report = ChangeSetService.report_of(cs)
            report.lint.extend(
                LintFinding(
                    rule_id=CAPSULE_COVERAGE,
                    severity="low",
                    message=f"the capsule has no {label} yet",
                    evidence=label,
                )
                for label in gaps
            )
            cs.validation = report.model_dump(mode="json")
            await self.session.flush()
        log.info(
            "lab.canon_entry_proposed",
            entity=entity.slug,
            change_set_id=str(cs.id),
            status=cs.status,
            branch=branch,
            version=build.manifest.version,
            gaps=len(gaps),
        )
        return await self.read(cs)
