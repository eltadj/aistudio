"""The stage of a place in the making of an episode (docs/plan.md 17.12; tickets M9-01, M9-02).

A person places a camera for a shot, then gives its view to the shot: the picture the browser
drew of the grey model goes with the shot's key image as what it is composed on, and the shot
takes the lens, the height and the framing of that camera. Nothing here writes the canon.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput, NotFound
from studio_core.logging import get_logger
from studio_core.production.shots import ShotChanges, edit_shot
from studio_core.stages.geometry import framing_of, pitch_of, placed_in, view_key
from studio_core.stages.model import Plate, StageCamera, StageContent
from studio_core.stages.service import (
    Body,
    StageService,
    StageShot,
    content_of,
    renamed,
)

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.staging")
EDITABLE = ("blocking", "animatic_review", "generating", "final_review")
MAX_RATIO_GAP = 0.01


@dataclass(frozen=True)
class ShotOnStage:
    """A shot filmed in the place, its people as volumes, and the view it was given."""

    found: StageShot
    camera: StageCamera | None  # the one whose view it uses
    fresh: bool  # the stage has not moved since

    @property
    def editable(self) -> bool:
        return self.found.episode.status in EDITABLE


@dataclass(frozen=True)
class StageView:
    place: models.Entity
    stage: models.Stage | None
    content: StageContent | None
    bodies: Mapping[UUID, Body]
    shots: Sequence[ShotOnStage]


class Staging:
    def __init__(self, session: AsyncSession, deps: StudioDeps) -> None:
        if deps.production is None:
            raise ConfigError("the production's configuration was not given to this process")
        self.session = session
        self.deps = deps
        self.config = deps.production.stage
        self.stages = StageService(session, self.config)

    # ------------------------------------------------------------------ reading
    async def view(self, entity_id: UUID) -> StageView:
        place = await self.stages.place(entity_id)
        row = await self.stages.of_place(entity_id)
        content = None if row is None else content_of(row)
        shots = await self.stages.shots_of(entity_id)
        seen = {p.entity.entity_id for s in shots for p in s.shot.placements}
        bodies = await self.stages.bodies(place.universe_id, sorted(seen))
        heights = {i: b.height_m for i, b in bodies.items()}
        out = []
        for s in shots:
            camera = content.camera(s.shot.camera.stage_camera_id) if content else None
            if content is None or camera is None or camera.plate is None:
                out.append(ShotOnStage(s, None, False))
                continue
            now = view_key(content, camera, s.aspect, s.shot.placements, heights)
            out.append(ShotOnStage(s, camera, camera.plate.key == now))
        return StageView(place, row, content, bodies, out)

    async def of_stage(self, stage_id: UUID) -> StageView:
        return await self.view((await self.stages.get(stage_id)).location_entity_id)

    # ------------------------------------------------------------------ writing
    async def create(self, entity_id: UUID) -> StageView:
        await self.stages.create(entity_id)
        return await self.view(entity_id)

    async def save(self, stage_id: UUID, content: StageContent) -> StageView:
        row = await self.stages.get(stage_id, lock=True)
        before = content_of(row)
        kept = {c.id for c in content.cameras}
        gone = [c for c in before.cameras if c.plate is not None and c.id not in kept]
        await self.stages.save(stage_id, content)
        await self._follow(row, renamed(before, content))
        for camera in gone:  # its shot keeps the lens and the framing, without the picture
            shot = await self._using(row, camera)
            if shot is not None:
                await edit_shot(self.session, self.deps, shot.row.id, ShotChanges(), view=None)
        return await self.view(row.location_entity_id)

    async def _follow(self, row: models.Stage, names: Mapping[str, str]) -> None:
        """Whoever stands on a mark that changes name stands on it still. Where people stand is
        the same, so nothing is to be made again."""
        if not names:
            return
        told = {old.casefold(): new for old, new in names.items()}
        for found in await self.stages.shots_of(row.location_entity_id):
            placements = [
                p.model_copy(update={"mark": told.get((p.mark or "").strip().casefold(), p.mark)})
                for p in found.shot.placements
            ]
            if placements != found.shot.placements:
                shot = found.shot.model_copy(update={"placements": placements})
                found.row.shot_ir = shot.model_dump(mode="json")
        await self.session.flush()

    async def _using(self, row: models.Stage, camera: StageCamera) -> StageShot | None:
        return next(
            (
                s
                for s in await self.stages.shots_of(row.location_entity_id)
                if s.row.id == camera.shot_id
                and s.shot.camera.stage_camera_id == camera.id
                and s.episode.status in EDITABLE
            ),
            None,
        )

    async def give_view(self, stage_id: UUID, camera_id: str, asset_id: UUID) -> StageView:
        """The picture of what a camera sees becomes the composition of its shot."""
        row = await self.stages.get(stage_id, lock=True)
        content = content_of(row)
        camera = content.camera(camera_id)
        if camera is None:
            raise NotFound(f"no camera {camera_id} on this stage")
        shots = await self.stages.shots_of(row.location_entity_id)
        found = next((s for s in shots if s.row.id == camera.shot_id), None)
        if found is None:
            raise InvalidInput("Cette caméra n’est pas celle d’un plan", field="camera_id")
        await self._check_picture(asset_id, found.aspect)
        place = await self.stages.place(row.location_entity_id)
        people = [p.entity.entity_id for p in found.shot.placements]
        bodies = await self.stages.bodies(place.universe_id, people)
        heights = {i: b.height_m for i, b in bodies.items()}
        placed = placed_in(content, camera, found.aspect, found.shot.placements, heights)
        key = view_key(content, camera, found.aspect, found.shot.placements, heights)
        plate = Plate(asset_id=asset_id, key=key, placed=placed)
        row.cameras = [
            (c.model_copy(update={"plate": plate}) if c.id == camera_id else c).model_dump(
                mode="json"
            )
            for c in content.cameras
        ]
        await self.session.flush()
        before = found.shot.camera
        await edit_shot(
            self.session,
            self.deps,
            found.row.id,
            ShotChanges(
                framing=framing_of(placed, self.config) if placed else before.framing,
                pitch_deg=pitch_of(camera),
                lens_mm=camera.lens_mm,
            ),
            view=camera.id,
        )
        log.info("stage.view_given", shot=found.row.key, camera=camera_id, people=len(placed))
        return await self.view(row.location_entity_id)

    async def _check_picture(self, asset_id: UUID, aspect: str) -> None:
        asset = await self.session.get(models.Asset, asset_id)
        if asset is None:
            raise NotFound(f"asset {asset_id} not found")
        w, h = (int(n) for n in aspect.split(":"))
        shape = asset.width / asset.height if asset.width and asset.height else 0
        if asset.kind != "image" or abs(shape / (w / h) - 1) > MAX_RATIO_GAP:
            raise InvalidInput(f"La vue d’un plan est une image {aspect}", field="asset_id")


__all__ = ["ShotOnStage", "StageView", "Staging"]
