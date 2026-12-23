"""A person's changes to one shot (docs/plan.md 16 and 17; ticket M5-08), and the same shot
taken to the Lab to try things without touching the episode."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir.prompt import MentionSegment, PromptDoc, TextSegment
from studio_core.ir.shot import CameraSpec, Framing, ShotIR
from studio_core.lab.explorations import Brief, ExplorationService
from studio_core.logging import get_logger
from studio_core.production.pictures import key_images
from studio_core.production.script import episode_row
from studio_core.production.state import expect, progress

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.shots")
Move = Literal[
    "static",
    "push_in",
    "pull_out",
    "pan_left",
    "pan_right",
    "tilt_up",
    "tilt_down",
    "handheld",
    "orbit",
]
FRAMED = {
    Framing.ECU: "Extreme close-up",
    Framing.CU: "Close-up",
    Framing.MCU: "Medium close-up",
    Framing.MS: "Medium shot",
    Framing.MWS: "Medium wide shot",
    Framing.WS: "Wide shot",
    Framing.INSERT: "Insert",
}


class ShotChanges(BaseModel):
    """Omitted fields are kept."""

    model_config = ConfigDict(extra="forbid")

    framing: Framing | None = None
    move: Move | None = None
    yaw_deg: float | None = Field(default=None, ge=-180, le=180)
    pitch_deg: float | None = Field(default=None, ge=-90, le=90)
    lens_mm: float | None = Field(default=None, ge=8, le=200)
    duration_s: float | None = Field(default=None, gt=0.5, le=30)
    description: str | None = Field(default=None, min_length=1, max_length=1000)
    intent: str | None = Field(default=None, max_length=500)


async def shot_of(session: AsyncSession, shot_id: UUID) -> models.Shot:
    found = await session.get(models.Shot, shot_id)
    if found is None:
        raise NotFound(f"shot {shot_id} not found")
    return found


async def edit_shot(
    session: AsyncSession, deps: StudioDeps, shot_id: UUID, changes: ShotChanges
) -> models.Shot:
    """A new version of the shot: its key image and its clip are made again when they are
    launched, the others stay."""
    shot = await shot_of(session, shot_id)
    row = await episode_row(session, shot.episode_id, lock=True)
    expect(row.episode, "blocking", "animatic_review", "generating", "final_review")
    given = changes.model_dump(exclude_none=True)
    before = ShotIR.model_validate(shot.shot_ir)
    seconds = given.get("duration_s")
    if seconds is not None and deps.production is not None:
        limits = deps.production.shots
        if not limits.min_s <= seconds <= limits.max_s:
            raise InvalidInput(
                f"Un plan dure entre {limits.min_s:g} et {limits.max_s:g} s", field="duration_s"
            )
        seconds = given["duration_s"] = round(seconds / limits.step_s) * limits.step_s
    camera = {k: v for k, v in given.items() if k in CameraSpec.model_fields}
    after = ShotIR.model_validate(
        {
            **before.model_dump(mode="json"),
            **{k: v for k, v in given.items() if k not in camera},
            "camera": {**before.camera.model_dump(mode="json"), **camera},
        }
    )
    if after == before:
        return shot
    shot.shot_ir = after.model_dump(mode="json")
    shot.ir_version += 1
    await session.flush()
    await deps.compiler(session).compile(row.episode.id)
    await progress(session, row.episode, row.universe.id)
    log.info("shot.edited", shot=shot.key, version=shot.ir_version, fields=sorted(given))
    return shot


async def shot_prompt(session: AsyncSession, shot: ShotIR) -> PromptDoc:
    """The shot as a person would write it: who and where are mentions."""
    refs = {p.entity.entity_id: p.entity for p in shot.placements}
    refs.setdefault(shot.location.entity_id, shot.location)
    e = models.Entity
    names = {r.id: r.name for r in await session.scalars(select(e).where(e.id.in_(refs)))}
    text = f"{FRAMED[shot.camera.framing]}. {shot.description.strip()}"
    actions = [p for p in shot.placements if p.action.strip()]
    if actions:
        said = "; ".join(f"{names.get(p.entity.entity_id, '')} {p.action.strip()}" for p in actions)
        text += f" {said}."
    if (place := names.get(shot.location.entity_id)) and place.lower() not in text.lower():
        text += f" In {place}."
    known = {name: refs[i] for i, name in names.items() if name}
    if not known:
        return PromptDoc.of_text(text)
    pattern = "|".join(re.escape(n) for n in sorted(known, key=len, reverse=True))
    segments: list[TextSegment | MentionSegment] = []
    for part in re.split(rf"\b({pattern})\b", text):
        if part in known:
            segments.append(MentionSegment(entity=known[part], label=part))
        elif part:
            segments.append(TextSegment(text=part))
    return PromptDoc(segments=list(segments))


async def open_in_lab(
    session: AsyncSession, deps: StudioDeps, shot_id: UUID, *, created_by: str
) -> models.Exploration:
    """A scene of the Lab that starts from this shot: its words, its key image. The episode is
    not changed, and nothing made there enters it by itself."""
    shot = await shot_of(session, shot_id)
    row = await episode_row(session, shot.episode_id)
    assert deps.ui is not None
    images = await key_images(session, row.episode, {shot.id: ""})
    return await ExplorationService(session, deps.ui).create(
        row.universe.id,
        "scene",
        created_by=created_by,
        title=f"Épisode {row.episode.number}, plan {shot.ordinal}",
        brief=Brief(
            prompt=await shot_prompt(session, ShotIR.model_validate(shot.shot_ir)),
            asset_ids=[m.asset.id for m in images.values()],
            shot_id=shot.id,
        ),
    )


__all__ = ["ShotChanges", "edit_shot", "open_in_lab", "shot_of", "shot_prompt"]
