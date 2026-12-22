"""The versions of an entity's capsule (docs/plan.md 17.5 S9; ticket L2-05).

What the canon holds is the list of published versions, each a stored manifest in force from a
story time. The references of the entity are the working copy: approving or adding one changes
nothing in the story until a person publishes the next version.

- `CapsuleVersions.published`: every version on main (and the branch), oldest first;
- `working`: what the working copy adds to or removes from the version in force;
- `propose`: the change set that publishes the working copy, held for a person's approval;
- `restore`: the working copy put back as it was in a version. The canon does not move.

A published plan is never touched: a generation keeps the SHA-256 of the references it was
made with, and a story time before the new version still reads the earlier one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import Actor, AssetService, CapsuleService
from studio_core.db import models
from studio_core.errors import Forbidden, InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir import CapsuleManifest
from studio_core.ir.base import StoryTime
from studio_core.lab.canon_entry import PENDING
from studio_core.lab.capsule_build import REF_ROLES, CapsuleBuilder
from studio_core.lab.manifests import read_manifest
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import CapsuleVersionPublished, EventOp
from studio_core.ledger.lint.base import CanonLinter
from studio_core.ledger.projections import Projector
from studio_core.ledger.store import MAIN
from studio_core.logging import get_logger

log = get_logger("lab.versions")

IN_CANON = ("canonical", "approved")


@dataclass(frozen=True)
class CapsuleVersion:
    version: int
    manifest_sha256: str
    manifest: CapsuleManifest | None  # None when the store no longer holds it
    branch: str
    story_pos: int
    published_at: datetime
    in_force: bool  # the one a scene without an episode uses


@dataclass(frozen=True)
class WorkingCopy:
    """What publishing now would change in the version in force."""

    added: list[UUID] = field(default_factory=list)  # assets
    removed: list[UUID] = field(default_factory=list)
    changed: bool = False  # also when only an official image or a role changed


@dataclass(frozen=True)
class Restored:
    version: int
    approved: int  # references of the version, approved again
    set_aside: int  # approved since, back to « à valider »


def _content(manifest: CapsuleManifest) -> tuple[frozenset[tuple[UUID, str]], frozenset[UUID]]:
    return (
        frozenset((i.asset_id, str(i.role)) for i in manifest.items),
        frozenset(manifest.anchors),
    )


class CapsuleVersions:
    def __init__(
        self,
        session: AsyncSession,
        *,
        assets: AssetService,
        builder: CapsuleBuilder,
        linter: CanonLinter | None = None,
    ) -> None:
        self.session = session
        self.assets = assets
        self.builder = builder
        self.linter = linter

    async def _entity(self, entity_id: UUID) -> models.Entity:
        entity = await self.session.get(models.Entity, entity_id)
        if entity is None:
            raise NotFound(f"entity {entity_id} does not exist", entity_id=str(entity_id))
        return entity

    async def published(self, entity_id: UUID, *, branch: str = MAIN) -> list[CapsuleVersion]:
        entity = await self._entity(entity_id)
        e, b = models.Event, models.Branch
        rows = await self.session.execute(
            select(e.payload, e.branch, e.story_pos, e.decided_at)
            .join(b, and_(b.universe_id == e.universe_id, b.name == branch))
            .where(
                e.universe_id == entity.universe_id,
                e.type == "CapsuleVersionPublished",
                e.subject_id == entity_id,
                or_(e.branch == branch, and_(e.branch == MAIN, e.seq <= b.base_seq)),
                e.superseded_by.is_(None),
            )
            .order_by(e.seq)
        )
        found = [
            (int(p["version"]), str(p["manifest_sha256"]), br, pos, at) for p, br, pos, at in rows
        ]
        latest = max((v for v, *_ in found), default=0)
        return [
            CapsuleVersion(
                version=version,
                manifest_sha256=sha256,
                manifest=await read_manifest(self.assets, sha256),
                branch=on,
                story_pos=pos,
                published_at=at,
                in_force=version == latest,
            )
            for version, sha256, on, pos, at in found
        ]

    async def working(self, entity_id: UUID, *, branch: str = MAIN) -> WorkingCopy:
        """The approved references compared with the version in force."""
        published = await self.published(entity_id, branch=branch)
        current = next((v.manifest for v in published if v.in_force), None)
        if current is None:
            return WorkingCopy()
        build = await self.builder.build(entity_id, embed=False)
        now, then = build.manifest, current
        have, had = {i.asset_id for i in now.items}, {i.asset_id for i in then.items}
        return WorkingCopy(
            added=[i.asset_id for i in now.items if i.asset_id not in had],
            removed=[i.asset_id for i in then.items if i.asset_id not in have],
            changed=_content(now) != _content(then),
        )

    async def pending(self, entity_id: UUID) -> models.ChangeSet | None:
        """The proposal that would publish a version of this entity, while it waits."""
        entity = await self._entity(entity_id)
        cs = models.ChangeSet
        marker = [{"event": {"type": "CapsuleVersionPublished", "entity_id": str(entity_id)}}]
        return await self.session.scalar(
            select(cs)
            .where(
                cs.universe_id == entity.universe_id,
                cs.status.in_(PENDING),
                cs.ops.contains(marker),
            )
            .order_by(cs.created_at.desc(), cs.id.desc())
            .limit(1)
        )

    async def propose(
        self, entity_id: UUID, *, branch: str, story_pos: int, actor: Actor
    ) -> models.ChangeSet:
        """The next version, in force from `story_pos`, held for a person's approval. While a
        proposal waits, the same one is returned."""
        entity = await self._entity(entity_id)
        if entity.lifecycle not in IN_CANON:
            raise InvalidStateTransition(
                f"{entity.name} is {entity.lifecycle}: its first version is its canon entry",
                lifecycle=entity.lifecycle,
            )
        waiting = await self.pending(entity_id)
        if waiting is not None:
            if len(waiting.ops) == 1:
                return waiting
            # An outfit's canon entry gives its wearer the same version number (L2-02).
            raise InvalidStateTransition(
                f"another proposal already publishes a version of {entity.name}: "
                "approve or reject it first",
                change_set_id=str(waiting.id),
            )
        state = await Projector(self.session).entity_state(
            entity.universe_id, entity_id, at=story_pos, branch=branch
        )
        if not state.exists:
            raise InvalidInput(
                f"{entity.name} is not in the story yet at "
                f"episode {StoryTime.from_pos(story_pos).episode}",
                field="at",
            )
        if not (await self.working(entity_id, branch=branch)).changed:
            raise InvalidInput(
                f"the references of {entity.name} are those of the version in force",
                field="capsule",
            )
        build = await self.builder.build(entity_id, embed=False)
        if not build.manifest.items:
            raise InvalidInput(f"{entity.name} has no approved reference", field="capsule")
        version = build.manifest.version
        cs = await ChangeSetService(self.session, self.linter).propose(
            entity.universe_id,
            branch,
            [
                EventOp(
                    story_pos=story_pos,
                    source_ref=f"lab:{entity.slug}",
                    event=CapsuleVersionPublished(
                        entity_id=entity_id,
                        version=version,
                        manifest_sha256=build.manifest_asset.sha256,
                    ),
                )
            ],
            author_kind="human" if actor.is_human else "agent",
            author=actor.reviewer,
            summary=f"References of {entity.name} (capsule v{version})",
            auto_apply=False,
            hold=True,
        )
        log.info("lab.version_proposed", entity=entity.slug, version=version, status=cs.status)
        return cs

    async def restore(self, entity_id: UUID, version: int, *, actor: Actor) -> Restored:
        """The references as they were in `version`: those of it approved again (one retired
        since comes back as a new item), those approved since back to candidates."""
        if not actor.is_human:
            raise Forbidden("only a person restores a version", entity_id=str(entity_id))
        entity = await self._entity(entity_id)
        found = next((v for v in await self.published(entity_id) if v.version == version), None)
        if found is None:
            raise NotFound(f"{entity.name} has no version {version}", version=version)
        if found.manifest is None:
            raise NotFound(f"the content of version {version} is no longer stored", version=version)
        wanted = {(i.asset_id, i.role) for i in found.manifest.items}
        anchors = set(found.manifest.anchors)
        service = CapsuleService(self.session)
        items = await service.items(entity_id, statuses=("candidate", "approved", "retired"))
        items.sort(key=lambda i: ("approved", "candidate", "retired").index(i.status))
        approved = set_aside = 0
        done: set[tuple[UUID, object]] = set()
        for item in items:
            role = REF_ROLES.get(item.role)
            if role is None:
                continue  # an exclusion (« negative ») is in no version
            key = (item.asset_id, role)
            if key in wanted and key not in done:
                done.add(key)
                approved += await service.restore(
                    item, anchor=item.asset_id in anchors, actor=actor, version=version
                )
            elif item.status == "approved":
                await service.set_aside(item, actor=actor, version=version)
                set_aside += 1
        log.info(
            "lab.version_restored",
            entity=entity.slug,
            version=version,
            approved=approved,
            set_aside=set_aside,
            missing=len(wanted - done),
        )
        return Restored(version=version, approved=approved, set_aside=set_aside)
