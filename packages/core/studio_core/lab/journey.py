"""The guided journey of a new entity (docs/plan.md 17.7, steps 6 and 11; tickets L1-07, L1-09).

Choosing a concept (step 6) makes it the draft's main image and a `candidate` reference of
role `anchor`: not approved, not an anchor yet (that is a person's decision at step 10,
hard rule 11). Choosing another concept retires the candidate the previous choice left.

Choosing a voice (step 11) is itself the person's decision: the preview becomes an approved
reference of role `voice`, and the voice chosen before leaves the capsule. The provider's
voice id stays in the asset's `meta.voice` (M3-07).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets.capsules import Actor, CapsuleService
from studio_core.db import models
from studio_core.errors import Forbidden, InvalidInput, InvalidStateTransition, NotFound
from studio_core.lab.drafts import EntityDraftService
from studio_core.lab.generations import split_attrs
from studio_core.logging import get_logger

log = get_logger("lab.journey")


@dataclass(frozen=True)
class ChosenConcept:
    entity: models.Entity
    output: models.GenerationOutput
    item: models.CapsuleItem  # the candidate anchor reference


@dataclass(frozen=True)
class ChosenVoice:
    output: models.GenerationOutput
    asset: models.Asset
    item: models.CapsuleItem  # the approved voice reference


class JourneyService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def choose_concept(
        self, exploration: models.Exploration, output_id: UUID, *, actor: Actor
    ) -> ChosenConcept:
        """Step 6: the output becomes the draft's main image and a candidate anchor."""
        if exploration.entity_id is None:
            raise InvalidInput(
                "this exploration works on no entity: there is nothing to give a concept to",
                field="output_id",
            )
        o, g = models.GenerationOutput, models.Generation
        output = await self.session.scalar(
            select(o)
            .join(g, g.id == o.generation_id)
            .where(o.id == output_id, g.exploration_id == exploration.id)
            .with_for_update(of=o)
        )
        if output is None:
            raise NotFound(f"output {output_id} is not an output of this exploration")
        asset = await self.session.get(models.Asset, output.asset_id)
        if asset is None or asset.kind != "image":
            raise InvalidInput("a concept is an image", field="output_id")
        entity = await EntityDraftService(self.session).update(
            exploration.entity_id, thumbnail_asset_id=asset.id
        )
        output.state = "kept"
        capsule = CapsuleService(self.session)
        ci = models.CapsuleItem
        earlier = await self.session.scalars(
            select(ci).where(
                ci.entity_id == entity.id,
                ci.role == "anchor",
                ci.status == "candidate",
                ci.source_output_id.is_not(None),
                ci.source_output_id != output.id,
            )
        )
        for previous in list(earlier):
            await capsule.retire(previous.id, actor=actor, reason="another concept was chosen")
        item = await self.session.scalar(
            select(ci).where(
                ci.entity_id == entity.id,
                ci.asset_id == asset.id,
                ci.role == "anchor",
                ci.status != "retired",
            )
        )
        if item is None:
            known, _ = split_attrs(output.attrs)
            item = await capsule.add(
                entity.id,
                asset.id,
                role="anchor",
                actor=actor,
                tags=list(output.tags),
                view_yaw=known.view_yaw,
                source_output_id=output.id,
                attrs=known.model_dump(mode="json", exclude_none=True, exclude={"ir_version"}),
            )
        await self.session.flush()
        log.info(
            "lab.concept_chosen",
            exploration_id=str(exploration.id),
            entity_id=str(entity.id),
            output_id=str(output.id),
        )
        return ChosenConcept(entity=entity, output=output, item=item)

    async def choose_voice(
        self,
        exploration: models.Exploration,
        output_id: UUID,
        *,
        actor: Actor,
        entity_id: UUID | None = None,
    ) -> ChosenVoice:
        """Step 11: the sound heard becomes the entity's voice (approved, role `voice`). A
        voice exploration (S10) works on nobody: `entity_id` says whose voice it is."""
        if not actor.is_human:
            raise Forbidden("only a person chooses a voice", output_id=str(output_id))
        entity_id = entity_id or exploration.entity_id
        if entity_id is None:
            raise InvalidInput("say whose voice it is", field="entity_id")
        entity = await self.session.get(models.Entity, entity_id)
        if entity is None or entity.universe_id != exploration.universe_id:
            raise NotFound(f"entity {entity_id} does not exist in this universe")
        if entity.lifecycle == "archived":
            raise InvalidStateTransition(f"{entity.name} is archived")
        o, g = models.GenerationOutput, models.Generation
        output = await self.session.scalar(
            select(o)
            .join(g, g.id == o.generation_id)
            .where(o.id == output_id, g.exploration_id == exploration.id)
            .with_for_update(of=o)
        )
        if output is None:
            raise NotFound(f"output {output_id} is not an output of this exploration")
        if output.state == "rejected":
            raise InvalidInput("a rejected output cannot become the voice", field="output_id")
        asset = await self.session.get(models.Asset, output.asset_id)
        if asset is None or asset.kind != "audio":
            raise InvalidInput("a voice is an audio output", field="output_id")
        output.state = "kept"
        capsule = CapsuleService(self.session)
        ci = models.CapsuleItem
        live = list(
            await self.session.scalars(
                select(ci).where(
                    ci.entity_id == entity_id,
                    ci.role == "voice",
                    ci.status != "retired",
                )
            )
        )
        for previous in live:
            if previous.asset_id != asset.id:
                await capsule.retire(previous.id, actor=actor, reason="another voice was chosen")
        item = next((i for i in live if i.asset_id == asset.id), None)
        if item is None:
            item = await capsule.add(
                entity_id,
                asset.id,
                role="voice",
                actor=actor,
                tags=list(output.tags),
                source_output_id=output.id,
            )
        if item.status == "candidate":
            item = await capsule.approve(item.id, actor=actor, note="voice chosen at step 11")
        await self.session.flush()
        log.info(
            "lab.voice_chosen",
            exploration_id=str(exploration.id),
            entity_id=str(entity_id),
            output_id=str(output.id),
            capsule_item_id=str(item.id),
        )
        return ChosenVoice(output=output, asset=asset, item=item)
