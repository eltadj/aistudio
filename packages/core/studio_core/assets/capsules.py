"""Identity capsules: the references of an entity (docs/plan.md, sections 2, 7 and 15).

A capsule item is an asset with a role (view, expression, outfit, voice, ...). It enters as
`candidate`, is `approved` (by a human, or later by the drift-guarded enrichment of M8-05),
and leaves by being `retired`; a retired item never comes back.

Anchors are the canonical images of a capsule and are never replaced automatically:
only a human marks an anchor, and only a human retires one.

    candidate ──approve──▶ approved ──retire──▶ retired
        └─────────────retire──────────────────────▲

Restoring a published version (L2-05) is a person's gesture on the whole working copy: an
approved item the version does not hold goes back to `candidate` (`set_aside`), one it holds
is approved again, as a new item if it was retired since (`restore`).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, get_args

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import (
    AlreadyExists,
    Forbidden,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
)
from studio_core.ids import uuid7
from studio_core.logging import get_logger

CapsuleRole = Literal[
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
]
CapsuleStatus = Literal["candidate", "approved", "retired"]
ActorKind = Literal["human", "agent", "system"]
CAPSULE_ROLES: tuple[str, ...] = get_args(CapsuleRole)  # same order as models.CAPSULE_ROLES

# Asset kinds each role accepts.
ROLE_KINDS: dict[str, frozenset[str]] = {
    "motion": frozenset({"video"}),
    "voice": frozenset({"audio"}),
    "plate": frozenset({"image", "video"}),
    **{
        role: frozenset({"image"})
        for role in ("anchor", "view", "expression", "outfit", "detail", "negative", "style")
    },
}
TRANSITIONS: dict[str, frozenset[str]] = {
    "candidate": frozenset({"approved", "retired"}),
    "approved": frozenset({"retired"}),
    "retired": frozenset(),
}

log = get_logger("capsules")


@dataclass(frozen=True, slots=True)
class Actor:
    """Who acts on a capsule. Humans are named by their e-mail, agents by their role."""

    kind: ActorKind
    name: str

    @property
    def is_human(self) -> bool:
        return self.kind == "human"

    @property
    def reviewer(self) -> str:
        return self.name if self.is_human else f"{self.kind}:{self.name}"


def _yaw(value: int | None) -> int | None:
    """Degrees, normalised to [-180, 180)."""
    if value is None:
        return None
    return (value + 180) % 360 - 180


class CapsuleService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------ reads
    async def get(self, item_id: uuid.UUID, *, lock: bool = False) -> models.CapsuleItem:
        stmt = select(models.CapsuleItem).where(models.CapsuleItem.id == item_id)
        if lock:
            stmt = stmt.with_for_update()
        item = (await self.session.execute(stmt)).scalar_one_or_none()
        if item is None:
            raise NotFound(f"capsule item {item_id} not found", item_id=str(item_id))
        return item

    async def items(
        self,
        entity_id: uuid.UUID,
        *,
        statuses: Sequence[str] = ("candidate", "approved"),
        role: str | None = None,
    ) -> list[models.CapsuleItem]:
        ci = models.CapsuleItem
        stmt = (
            select(ci)
            .where(ci.entity_id == entity_id, ci.status.in_(statuses))
            .order_by(ci.created_at, ci.id)
        )
        if role is not None:
            stmt = stmt.where(ci.role == role)
        return list((await self.session.execute(stmt)).scalars())

    async def anchors(self, entity_id: uuid.UUID) -> list[models.CapsuleItem]:
        """Approved anchors: the references every generation of this entity starts from."""
        return [i for i in await self.items(entity_id, statuses=("approved",)) if i.is_anchor]

    # ------------------------------------------------------------------ writes
    async def add(
        self,
        entity_id: uuid.UUID,
        asset_id: uuid.UUID,
        *,
        role: str,
        actor: Actor,
        tags: Sequence[str] = (),
        view_yaw: int | None = None,
        view_pitch: int | None = None,
        outfit_slug: str | None = None,
        source_output_id: uuid.UUID | None = None,
        attrs: dict[str, Any] | None = None,
    ) -> models.CapsuleItem:
        """A new `candidate` reference (from a Lab output: `source_output_id`, its `attrs`)."""
        if role not in CAPSULE_ROLES:
            raise InvalidInput(
                f"unknown capsule role {role!r}", field="role", allowed=CAPSULE_ROLES
            )
        entity = await self.session.get(models.Entity, entity_id)
        if entity is None:
            raise NotFound(f"entity {entity_id} not found", entity_id=str(entity_id))
        asset = await self.session.get(models.Asset, asset_id)
        if asset is None:
            raise NotFound(f"asset {asset_id} not found", asset_id=str(asset_id))
        if asset.kind not in ROLE_KINDS[role]:
            raise InvalidInput(
                f"a {role} reference must be {' or '.join(sorted(ROLE_KINDS[role]))}, "
                f"not {asset.kind}",
                field="asset_id",
            )
        if view_pitch is not None and not -90 <= view_pitch <= 90:
            raise InvalidInput("view_pitch must be between -90 and 90 degrees", field="view_pitch")
        ci = models.CapsuleItem
        duplicate = (
            await self.session.execute(
                select(ci.id).where(
                    ci.entity_id == entity_id,
                    ci.asset_id == asset_id,
                    ci.role == role,
                    ci.status != "retired",
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise AlreadyExists(
                f"asset {asset_id} is already a {role} reference of {entity.slug}",
                item_id=str(duplicate),
            )
        item = models.CapsuleItem(
            id=uuid7(),  # time-ordered: (created_at, id) is insertion order
            entity_id=entity_id,
            asset_id=asset_id,
            role=role,
            tags=sorted(set(tags)),
            view_yaw=_yaw(view_yaw),
            view_pitch=view_pitch,
            outfit_slug=outfit_slug,
            is_anchor=False,
            status="candidate",
            source_output_id=source_output_id,
            attrs=attrs or {},
        )
        self.session.add(item)
        await self.session.flush()
        await self.session.refresh(item)
        log.info(
            "capsule.item_added",
            item_id=str(item.id),
            entity=entity.slug,
            role=role,
            actor=actor.reviewer,
        )
        return item

    async def share(
        self, item: models.CapsuleItem, entity_id: uuid.UUID, *, role: str, outfit_slug: str
    ) -> models.CapsuleItem:
        """The same approved image as a reference of another entity: an outfit's image in the
        capsule of who wears it (L2-02). The person's approval goes with it; sharing twice
        gives the item already there."""
        if item.status != "approved":
            raise InvalidStateTransition(
                f"capsule item {item.id} is {item.status}: only an approved one is shared",
                status=item.status,
            )
        shared = await self.live(entity_id, item.asset_id, role)
        if shared is None:
            shared = models.CapsuleItem(
                id=uuid7(),
                entity_id=entity_id,
                asset_id=item.asset_id,
                role=role,
                tags=list(item.tags),
                view_yaw=item.view_yaw,
                view_pitch=item.view_pitch,
                source_output_id=item.source_output_id,
                attrs=dict(item.attrs),
                embedding=item.embedding,
                embedding_model=item.embedding_model,
            )
            self.session.add(shared)
        shared.outfit_slug = outfit_slug
        shared.status = "approved"
        shared.approved_at = shared.approved_at or item.approved_at
        await self.session.flush()
        log.info(
            "capsule.item_shared",
            item_id=str(shared.id),
            from_item=str(item.id),
            entity_id=str(entity_id),
            role=role,
            outfit=outfit_slug,
        )
        return shared

    async def restore(
        self, item: models.CapsuleItem, *, anchor: bool, actor: Actor, version: int
    ) -> int:
        """Approved again as it was in a published version; 1 when something changed."""
        if item.status == "approved" and item.is_anchor == anchor:
            return 0
        if item.status == "retired":
            item = models.CapsuleItem(
                id=uuid7(),
                entity_id=item.entity_id,
                asset_id=item.asset_id,
                role=item.role,
                tags=list(item.tags),
                view_yaw=item.view_yaw,
                view_pitch=item.view_pitch,
                outfit_slug=item.outfit_slug,
                source_output_id=item.source_output_id,
                attrs=dict(item.attrs),
                embedding=item.embedding,
                embedding_model=item.embedding_model,
            )
            self.session.add(item)
        item.is_anchor = anchor
        item.status = "approved"
        item.approved_at = datetime.now(UTC)
        await self.session.flush()
        reasons = ["restored", *(["anchor"] if anchor else [])]
        self._review(item, "accept", actor, reasons, f"version {version}")
        await self.session.flush()
        return 1

    async def set_aside(self, item: models.CapsuleItem, *, actor: Actor, version: int) -> None:
        """An approved reference that a restored version does not hold: to review again."""
        item.status = "candidate"
        item.is_anchor = False
        item.approved_at = None
        self._review(item, "reject", actor, ["set_aside"], f"version {version} restored")
        await self.session.flush()

    async def live(
        self, entity_id: uuid.UUID, asset_id: uuid.UUID, role: str
    ) -> models.CapsuleItem | None:
        """The candidate or approved item holding `asset_id` in `role` for the entity."""
        ci = models.CapsuleItem
        found: models.CapsuleItem | None = await self.session.scalar(
            select(ci).where(
                ci.entity_id == entity_id,
                ci.asset_id == asset_id,
                ci.role == role,
                ci.status != "retired",
            )
        )
        return found

    async def approve_in_place(
        self, item: models.CapsuleItem, *, actor: Actor
    ) -> models.CapsuleItem:
        """The second half of « Ajouter aux références » (ST-19): a person approves the item in
        the same gesture; an item already approved is left as it is."""
        if not actor.is_human:
            raise Forbidden("only a person approves a reference", item_id=str(item.id))
        if item.status == "candidate":
            return await self.approve(item.id, actor=actor)
        return item

    async def update(
        self,
        item_id: uuid.UUID,
        *,
        actor: Actor,
        tags: Sequence[str] | None = None,
        attrs: dict[str, Any] | None = None,
        view_pitch: int | None = None,
        outfit_slug: str | None = None,
        clear_outfit: bool = False,
    ) -> models.CapsuleItem:
        """Correct a live reference: tags, metadata (`attrs`, already merged and validated by
        the caller; its `view_yaw` is the item's angle), pitch, outfit. Not a retired one."""
        item = await self.get(item_id, lock=True)
        if item.status == "retired":
            raise InvalidStateTransition(
                f"capsule item {item_id} is retired: it cannot change", status=item.status
            )
        if tags is not None:
            item.tags = sorted({t for t in tags if t})
        if attrs is not None:
            item.attrs = attrs
            item.view_yaw = _yaw(attrs.get("view_yaw"))
        if view_pitch is not None:
            if not -90 <= view_pitch <= 90:
                raise InvalidInput(
                    "view_pitch must be between -90 and 90 degrees", field="view_pitch"
                )
            item.view_pitch = view_pitch
        if outfit_slug is not None or clear_outfit:
            item.outfit_slug = outfit_slug
        await self.session.flush()
        log.info("capsule.item_updated", item_id=str(item.id), actor=actor.reviewer)
        return item

    async def approve(
        self,
        item_id: uuid.UUID,
        *,
        actor: Actor,
        anchor: bool = False,
        note: str | None = None,
    ) -> models.CapsuleItem:
        """`candidate` → `approved`. `anchor=True` (implied by the `anchor` role) also marks it
        as an anchor, which only a human may do; an approved item can be made an anchor later."""
        item = await self.get(item_id, lock=True)
        anchor = anchor or item.role == "anchor"
        if anchor and not actor.is_human:
            raise Forbidden("only a human can mark an anchor", item_id=str(item_id))
        if item.status == "approved":
            if not anchor or item.is_anchor:
                raise InvalidStateTransition(
                    f"capsule item {item_id} is already approved", status=item.status
                )
        else:
            self._check_transition(item, "approved")
        if anchor:
            asset = await self.session.get(models.Asset, item.asset_id)
            if asset is None or asset.kind != "image":
                raise InvalidInput("an anchor must be an image", item_id=str(item_id))
            item.is_anchor = True
        if item.status != "approved":
            item.status = "approved"
            item.approved_at = datetime.now(UTC)
        self._review(item, "accept", actor, ["anchor"] if anchor else [], note)
        await self.session.flush()
        log.info(
            "capsule.item_approved",
            item_id=str(item.id),
            anchor=item.is_anchor,
            actor=actor.reviewer,
        )
        return item

    async def retire(self, item_id: uuid.UUID, *, actor: Actor, reason: str) -> models.CapsuleItem:
        """Take a reference out of the capsule for good. Anchors: humans only."""
        if not reason.strip():
            raise InvalidInput("say why the reference is retired", field="reason")
        item = await self.get(item_id, lock=True)
        if item.is_anchor and not actor.is_human:
            raise Forbidden("an anchor can only be retired by a human", item_id=str(item_id))
        self._check_transition(item, "retired")
        item.status = "retired"
        self._review(item, "reject", actor, ["retired"], reason)
        await self.session.flush()
        log.info(
            "capsule.item_retired",
            item_id=str(item.id),
            anchor=item.is_anchor,
            actor=actor.reviewer,
        )
        return item

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _check_transition(item: models.CapsuleItem, target: str) -> None:
        if target not in TRANSITIONS[item.status]:
            raise InvalidStateTransition(
                f"capsule item {item.id} is {item.status}, it cannot become {target}",
                status=item.status,
                target=target,
            )

    def _review(
        self,
        item: models.CapsuleItem,
        verdict: str,
        actor: Actor,
        reasons: list[str],
        note: str | None,
    ) -> None:
        self.session.add(
            models.Review(
                item_type="capsule_item",
                item_id=item.id,
                verdict=verdict,
                reasons=reasons,
                note=note,
                reviewer=actor.reviewer,
            )
        )
