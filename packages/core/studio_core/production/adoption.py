"""A video of the Lab kept as a take of an episode (docs/plan.md 13 and 17.9; ticket M7-03).

    videos   what the Lab filmed in this universe, and whether each one fits the clip
    adopt    one of them becomes a take: it is stored already, and is then read like any clip

Nothing is made again: the take points at the generation of the Lab, so its request, its
references and its exploration stay its story. Only checking it costs something. A generation
is one take at most.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput, NotFound
from studio_core.ir.generation import GenerationUnitIR
from studio_core.production.script import episode_row
from studio_core.production.state import expect

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

Misfit = Literal["shape", "length"]
READ_AT_MOST = 200  # the last videos of the universe


@dataclass(frozen=True)
class LabVideo:
    """A video of the Lab, seen from a clip."""

    generation: models.Generation
    asset: models.Asset
    exploration: models.Exploration | None
    from_here: bool  # made from a shot of this clip (« Ouvrir dans le Lab »)
    misfit: Misfit | None  # why it cannot be a take of this clip


@dataclass(frozen=True)
class LabVideos:
    unit: GenerationUnitIR
    usd: Decimal  # what checking one costs
    videos: list[LabVideo]


class Adoption:
    def __init__(self, session: AsyncSession, deps: StudioDeps) -> None:
        if deps.qc is None or deps.production is None:
            raise ConfigError("the production is not configured in this process")
        self.session = session
        self.deps = deps
        self.max_ratio_gap = deps.production.takes.max_ratio_gap
        self.max_duration_gap_s = deps.qc.samples.max_duration_gap_s

    async def videos(self, unit_id: UUID) -> LabVideos:
        """Those that fit first, and among them those made from this clip."""
        unit = await self.deps.compiler(self.session).unit(unit_id)
        universe = (await episode_row(self.session, unit.episode_id)).universe.id
        found = await self._videos(unit, universe)
        ir = GenerationUnitIR.model_validate(unit.unit_ir)
        return LabVideos(
            unit=ir,
            usd=self.deps.takes(self.session).checking_usd(ir),
            videos=sorted(found, key=lambda v: (v.misfit is not None, not v.from_here)),
        )

    async def adopt(self, unit_id: UUID, generation_id: UUID, *, by: str) -> models.Take:
        """This video is a take of the clip from now on. The caller commits, then wakes the
        episode, which reads it."""
        unit = await self.deps.compiler(self.session).unit(unit_id)
        row = await episode_row(self.session, unit.episode_id, lock=True)
        expect(row.episode, "generating", "final_review")
        found = await self._videos(unit, row.universe.id, generation_id)
        if not found:
            raise NotFound("Cette vidéo n’est pas dans le Lab de cet univers, ou sert déjà")
        [video] = found
        ir = GenerationUnitIR.model_validate(unit.unit_ir)
        if video.misfit == "shape":
            raise InvalidInput(
                f"Cette vidéo n’a pas le format du clip ({ir.aspect})", field="generation_id"
            )
        if video.misfit == "length":
            raise InvalidInput(
                f"Cette vidéo ne dure pas {ir.duration_s} s comme le clip", field="generation_id"
            )
        return await self.deps.takes(self.session).open_adopted(
            unit_id, video.generation, video.asset, by=by
        )

    async def _videos(
        self, unit: models.GenerationUnit, universe_id: UUID, generation_id: UUID | None = None
    ) -> list[LabVideo]:
        g, o, a, x, t = (
            models.Generation,
            models.GenerationOutput,
            models.Asset,
            models.Exploration,
            models.Take,
        )
        asked = (
            select(g, a, x)
            .join(o, o.generation_id == g.id)
            .join(a, a.id == o.asset_id)
            .outerjoin(x, x.id == g.exploration_id)
            .where(
                g.universe_id == universe_id,
                g.episode_id.is_(None),
                g.media == "video",
                g.status == "completed",
                o.state != "rejected",
                ~exists().where(t.generation_id == g.id),
            )
            .order_by(g.created_at.desc(), g.id, o.index)
            .limit(READ_AT_MOST)
        )
        if generation_id is not None:
            asked = asked.where(g.id == generation_id)
        ir = GenerationUnitIR.model_validate(unit.unit_ir)
        shots = {str(i) for i in unit.shot_ids}
        found: dict[UUID, LabVideo] = {}
        for generation, asset, exploration in await self.session.execute(asked):
            origin = exploration.brief.get("shot_id") if exploration else None
            found.setdefault(
                generation.id,
                LabVideo(generation, asset, exploration, origin in shots, self._misfit(asset, ir)),
            )
        return list(found.values())

    def _misfit(self, asset: models.Asset, unit: GenerationUnitIR) -> Misfit | None:
        across, down = (int(n) for n in unit.aspect.split(":"))
        wanted = across / down
        if not asset.width or not asset.height:
            return "shape"
        if abs(asset.width / asset.height - wanted) / wanted > self.max_ratio_gap:
            return "shape"
        if abs((asset.duration_ms or 0) / 1000 - unit.duration_s) > self.max_duration_gap_s:
            return "length"
        return None


__all__ = ["Adoption", "LabVideo", "LabVideos", "Misfit"]
