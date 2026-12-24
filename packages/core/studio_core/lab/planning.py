"""The references of one prompt, planned as `POST /references/plan` shows them (L1-04).

`plan_prompt` gathers what the planner reads (the mentioned entities with the capsule in
force, the images dropped in the prompt, the exploration's pinned and imported images, the
overrides), plans, and renders the provider text. The route and Claude's generation cards
(L1-12) call it, so a card launches exactly what the composer would have planned.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.config import LabPresetsConfig, UiConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import Operator, ReferenceOverride, SpecReference
from studio_core.ir.prompt import PromptDoc
from studio_core.lab.explorations import Brief, ExplorationService
from studio_core.lab.opening import FirstFrame, Opening, frames_of, with_frames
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
    tags_by_asset,
    temporary_references,
)
from studio_core.mentions import resolve_prompt
from studio_core.providers.base import ModelCapabilities, only_frames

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
    opening: Opening | None = None  # what a new video starts from (ST-37)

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
    first_frame: FirstFrame = None,
    bring_references: bool = False,
) -> PromptPlan:
    """Plan the references of `prompt_doc` within the limits of `caps`. Nothing is written.

    A new video that starts from an image is sent that image alone (`opening.py`): the references
    of whoever is mentioned and the images of the exploration go only if `bring_references`."""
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
    # What is made anew follows the universe's style image; an edit takes its style from its
    # source, and an exploration of a new style starts from nothing (L2-06).
    styled = caps.kind in ("image", "video") and operator == "generate"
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

    frames: tuple[UUID, ...] = ()
    if caps.kind == "video" and operator == "generate":
        gone = {o.target_asset_id for o in overrides if o.op == "remove"}
        images = [t for t in temporary if t.item.media == "image" and t.item.asset_id not in gone]
        placed = [o.item for o in overrides if o.item is not None and o.item.media == "image"]
        frames = frames_of(
            first_frame,
            marked=[i.asset_id for i in placed if i.role is RefRole.KEYFRAME],
            dropped=[t.item.asset_id for t in images if t.source == "manual"],
            added=[i.asset_id for i in placed if i.entity is None],
            brought=[t.item.asset_id for t in images if t.source == "pinned"],
            mentions=bool(entities),
            ends=caps.supports.last_frame,
        )
    alone = bool(frames) and not bring_references
    if alone:
        # What stays behind can no longer be taken away or replaced.
        temporary = [t for t in temporary if t.source == "manual" or t.item.asset_id in frames]
        kept = {t.item.asset_id for t in temporary}
        overrides = [o for o in overrides if o.op in ("add", "pin") or o.target_asset_id in kept]

    # A video that starts from an image has its style there (ST-39).
    styled = styled and not frames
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
        [] if alone else entities,
        camera_id=camera_id,
        camera=presets.camera[camera_id],
        limits=limits,
        config=presets.references,
        outfits=dict(outfits or {}),
        temporary=temporary,
        style=style,
        overrides=list(overrides),
        scopes=scopes,
        sets_first=caps.kind == "video" and operator == "generate" and not frames,
    )
    if caps.kind == "video" and operator == "generate":
        plan = replace(plan, references=with_frames(plan.references, frames))
    opening = None
    if frames:
        behind = [e.name for e in entities if alone and any(i.media == "image" for i in e.items)]
        opening = Opening(
            first=frames[0],
            last=frames[1] if len(frames) > 1 else None,
            alone=all(r.item.asset_id in frames for r in plan.references),
            left_out=tuple(behind),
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
    dressed = [] if alone else entities
    wardrobes = {e.ref.entity_id: looks for e in dressed if len(looks := outfits_of(e)) > 1}
    text = render_prompt(resolved.prompt, plan.references, names)
    if opening and text and not only_frames(caps, [r.item for r in plan.references]):
        # Among references, the model has to be told which picture is the first one.
        tags = tags_by_asset(plan.references)
        opens = presets.references.start_prompt.format(tag=tags[opening.first])
        if opening.last is not None:
            opens += " " + presets.references.end_prompt.format(tag=tags[opening.last])
        text = f"{opens} {text}"
    said = guidance(plan.references, entities, (r.item.asset_id for r in style), presets.references)
    if caps.kind == "video" and operator == "generate":
        words = presets.references
        drawn = words.as_opened if opening else words.one_drawing
        said = " ".join(filter(None, (said, drawn, words.sharp_set)))
    return PromptPlan(
        prompt=f"{text if text[-1] in '.!?…' else text + '.'} {said}" if text and said else text,
        prompt_doc=resolved.prompt,
        plan=plan,
        camera_preset=camera_id,
        names=names,
        assets=rows,
        wardrobes=wardrobes,
        opening=opening,
    )
