"""DTOs of the stage of a place (docs/plan.md 16 and 17.12; M9-01, M9-02)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studio_core.db import models
from studio_core.ir.shot import Framing, Placement
from studio_core.production.staging import ShotOnStage, StageView
from studio_core.stages.model import Mark, Scenery, StageCamera, StageContent
from studio_core.stages.service import Body


class StageBodyOut(BaseModel):
    """What stands for somebody on the stage."""

    entity_id: UUID
    slug: str
    name: str
    kind: str
    height_m: float
    colour: str | None = Field(description="The first of their palette, #RRGGBB")

    @classmethod
    def of(cls, b: Body) -> StageBodyOut:
        return cls(
            entity_id=b.entity_id,
            slug=b.slug,
            name=b.name,
            kind=b.kind,
            height_m=b.height_m,
            colour=b.colour,
        )


class StageFigureOut(StageBodyOut):
    """Somebody a shot shows."""

    mark: str | None = Field(description="Where they stand; None: nobody has said")
    facing: Literal["camera", "left", "right", "away", "other"]

    @classmethod
    def placed(cls, p: Placement, b: Body) -> StageFigureOut:
        return cls(**StageBodyOut.of(b).model_dump(), mark=p.mark, facing=p.facing)


class StageShotViewOut(BaseModel):
    """The view a shot was given."""

    camera_id: str
    asset_id: UUID
    fresh: bool = Field(description="False: the stage has moved since")


class StageShotOut(BaseModel):
    """A shot of an episode being made, filmed in this place."""

    id: UUID
    key: str
    episode_id: UUID
    episode_number: int
    ordinal: int
    aspect: str
    description: str
    framing: Framing
    pitch_deg: float
    lens_mm: float
    editable: bool = Field(description="False: its episode takes no change now")
    figures: list[StageFigureOut]
    view: StageShotViewOut | None

    @classmethod
    def of(cls, s: ShotOnStage, view: StageView) -> StageShotOut:
        shot, camera = s.found.shot, s.camera
        placed = {p.entity.entity_id: p for p in shot.placements}
        return cls(
            id=s.found.row.id,
            key=s.found.row.key,
            episode_id=s.found.episode.id,
            episode_number=s.found.episode.number,
            ordinal=s.found.row.ordinal,
            aspect=s.found.aspect,
            description=shot.description,
            framing=shot.camera.framing,
            pitch_deg=shot.camera.pitch_deg,
            lens_mm=shot.camera.lens_mm,
            editable=s.editable,
            figures=[
                StageFigureOut.placed(p, view.bodies[i])
                for i, p in placed.items()
                if i in view.bodies and i != view.place.id
            ],
            view=StageShotViewOut(
                camera_id=camera.id, asset_id=camera.plate.asset_id, fresh=s.fresh
            )
            if camera is not None and camera.plate is not None
            else None,
        )


class StageOut(BaseModel):
    id: UUID
    entity_id: UUID
    version: int
    scenery: Scenery
    marks: list[Mark]
    cameras: list[StageCamera]

    @classmethod
    def of(cls, row: models.Stage, content: StageContent) -> StageOut:
        return cls(
            id=row.id,
            entity_id=row.location_entity_id,
            version=row.version,
            scenery=content.scenery,
            marks=content.marks,
            cameras=content.cameras,
        )


class StageViewOut(BaseModel):
    """All the screen needs: the stage if there is one, who may stand on it, its shots."""

    stage: StageOut | None
    bodies: list[StageBodyOut] = Field(description="The living of the universe, the oldest first")
    shots: list[StageShotOut] = Field(description="In the order of the story")

    @classmethod
    def of(cls, view: StageView) -> StageViewOut:
        return cls(
            stage=StageOut.of(view.stage, view.content) if view.stage and view.content else None,
            bodies=[
                StageBodyOut.of(b)
                for b in view.bodies.values()
                if b.kind in ("character", "creature")
            ],
            shots=[StageShotOut.of(s, view) for s in view.shots],
        )


class PlateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    camera_id: str = Field(min_length=1, max_length=64)
    asset_id: UUID = Field(description="The picture the browser drew of what it sees")


__all__ = ["PlateIn", "StageOut", "StageShotOut", "StageViewOut"]
