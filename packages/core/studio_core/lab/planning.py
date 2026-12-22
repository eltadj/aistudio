"""The references of one prompt, planned as `POST /references/plan` shows them (L1-04).

`plan_prompt` gathers what the planner reads (the mentioned entities with the capsule in
force, the images dropped in the prompt, the exploration's pinned and imported images, the
overrides), plans, and renders the provider text. The route and Claude's generation cards
(L1-12) call it, so a card launches exactly what the composer would have planned.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.config import LabPresetsConfig, UiConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir.generation import ReferenceItem
from studio_core.ir.lab import Operator, ReferenceOverride, SpecReference
from studio_core.ir.prompt import PromptDoc
from studio_core.lab.explorations import Brief, ExplorationService
from studio_core.lab.references import (
    LabReferencePlan,
    Limits,
    guidance,
    load_mentioned,
    outfits_of,
    plan_lab_references,
    render_prompt,
    scopes_of,
    style_references,
    temporary_references,
)
from studio_core.mentions import resolve_prompt
from studio_core.providers.base import ModelCapabilities

# Operators whose image source is the first input image (plan, section 10).
SOURCE_OPERATORS = frozenset({"edit", "variation", "upscale"})


@dataclass(frozen=True)
class PromptPlan:
    prompt: str  # the provider text, @ImageN tags placed
    prompt_doc: PromptDoc  # the prompt as written, mentions resolved
    plan: LabReferencePlan
    camera_preset: str
    names: dict[UUID, str]  # entity name by id, for the mentioned entities
    assets: dict[UUID, models.Asset]  # the planned references' assets
    # The looks to choose from, for the entities that have several (L2-02).
    wardrobes: dict[UUID, list[str | None]] = field(default_factory=dict)

    @property
    def references(self) -> list[SpecReference]:
        return self.plan.references


async def plan_prompt(
    session: AsyncSession,
    *,
    assets: AssetService,
    presets: LabPresetsConfig,
    ui: UiConfig,
    caps: ModelCapabilities,
    universe_id: UUID,
    prompt_doc: PromptDoc,
    operator: Operator = "generate",
    camera_preset: str | None = None,
    exploration_id: UUID | None = None,
    overrides: Sequence[ReferenceOverride] = (),
    outfits: Mapping[UUID, str] | None = None,
    story_pos: int | None = None,
) -> PromptPlan:
    """Plan the references of `prompt_doc` within the limits of `caps`. Nothing is written."""
    camera_id = camera_preset or presets.default_camera
    if camera_id not in presets.camera:
        raise InvalidInput(f"unknown camera preset {camera_id!r}", field="camera_preset")
    resolved = await resolve_prompt(session, universe_id, prompt_doc)
    entities = await load_mentioned(
        session, universe_id, resolved.prompt, assets=assets, story_pos=story_pos
    )

    temporary = await temporary_references(
        session, resolved.prompt.ref_asset_ids(), source="manual", reason="déposée dans le prompt"
    )
    # A new image follows the universe's style; a video takes it from its characters and places,
    # an edit from its source, and an exploration of a new style starts from nothing (L2-06).
    styled = caps.kind == "image" and operator == "generate"
    if exploration_id is not None:
        exploration = await ExplorationService(session, ui).get(exploration_id)
        if exploration.universe_id != universe_id:
            raise NotFound(f"exploration {exploration_id} does not exist in this universe")
        styled = styled and exploration.kind != "style"
        pinned_items = [ReferenceItem.model_validate(r) for r in exploration.pinned_refs]
        pinned_scopes = await scopes_of(session, (i.asset_id for i in pinned_items))
        temporary += [
            SpecReference(item=i, source="pinned", scope=pinned_scopes[i.asset_id])
            for i in pinned_items
        ]
        known = {i.asset_id for i in pinned_items}
        imported = [a for a in Brief.model_validate(exploration.brief).asset_ids if a not in known]
        temporary += await temporary_references(
            session, imported, source="pinned", reason="importée dans l’exploration"
        )

    universe = await session.get(models.Universe, universe_id) if styled else None
    style = style_references(universe, presets.references.style_images) if universe else []

    added = [o.item for o in overrides if o.item is not None]
    scopes = await scopes_of(session, (i.asset_id for i in added))
    reserved = 1 if caps.kind == "image" and operator in SOURCE_OPERATORS else 0
    limits = Limits(
        images=max(0, caps.max_ref_images - reserved),
        videos=caps.max_ref_videos
        if operator in SOURCE_OPERATORS or caps.supports.reference_videos
        else 0,
        audios=caps.max_ref_audios,
    )
    plan = plan_lab_references(
        entities,
        camera_id=camera_id,
        camera=presets.camera[camera_id],
        limits=limits,
        config=presets.references,
        outfits=dict(outfits or {}),
        temporary=temporary,
        style=style,
        overrides=list(overrides),
        scopes=scopes,
    )

    ids = [r.item.asset_id for r in plan.references]
    rows = {
        a.id: a for a in await session.scalars(select(models.Asset).where(models.Asset.id.in_(ids)))
    }
    for ref in plan.references:
        asset = rows.get(ref.item.asset_id)
        if asset is None:
            raise NotFound(f"asset {ref.item.asset_id} not found")
        if asset.sha256 != ref.item.sha256 or asset.kind != ref.item.media:
            raise InvalidInput(
                f"reference {ref.item.asset_id}: sha256 or media differs from the asset",
                field="overrides",
            )
    names = {e.ref.entity_id: e.name for e in entities}
    wardrobes = {e.ref.entity_id: looks for e in entities if len(looks := outfits_of(e)) > 1}
    text = render_prompt(resolved.prompt, plan.references, names)
    said = guidance(plan.references, entities, (r.item.asset_id for r in style), presets.references)
    return PromptPlan(
        prompt=f"{text if text[-1] in '.!?…' else text + '.'} {said}" if text and said else text,
        prompt_doc=resolved.prompt,
        plan=plan,
        camera_preset=camera_id,
        names=names,
        assets=rows,
        wardrobes=wardrobes,
    )
