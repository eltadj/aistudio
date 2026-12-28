"""An episode gives images back to its characters and its places (docs/plan.md 15 and 17.5;
ticket M8-05).

Once the montage is approved, an image is taken in the heart of the shots a person kept, where
one entity can be told from the others: a character alone in the frame, or a place with nobody
in it. Each becomes a `candidate` reference, with the take it comes from. Nothing enters the
capsule by itself: a person approves it, and an official reference is never replaced.

The drift guard: when images can be measured, one that is not close enough to the official
references is left out. When they cannot, the candidate says nothing of its likeness.
"""

from __future__ import annotations

import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import Actor, CapsuleService
from studio_core.db import models
from studio_core.errors import ConfigError
from studio_core.ir.shot import ShotIR
from studio_core.lab.generations import FROM_TAKE
from studio_core.lab.identity import IdentityService
from studio_core.lab.references import PERSON_KINDS
from studio_core.logging import get_logger
from studio_core.post.timeline import Cut, Timeline
from studio_core.production.montage import Kept, MontagePlan

if TYPE_CHECKING:
    from studio_core.config import EnrichConfig
    from studio_core.deps import StudioDeps

log = get_logger("production.enrich")
BY = Actor("agent", "episode")


@dataclass(frozen=True)
class Moment:
    """An image worth keeping: where it is in which take."""

    entity_id: UUID
    kept: Kept
    shot: ShotIR
    cut: Cut
    at_s: float  # in the clip

    def origin(self, plan: MontagePlan) -> dict[str, Any]:
        return {
            "episode_id": str(plan.episode_id),
            "episode_number": plan.number,
            "shot_id": str(self.cut.shot_id),
            "shot": self.cut.key,
            "take_id": str(self.kept.take.id),
            "clip_id": str(self.kept.clip.id),
            "at_s": round(self.at_s, 3),
        }


def alone(shot: ShotIR, cast: set[UUID]) -> UUID | None:
    """The one entity a shot shows for itself: a character with no other, else the empty place."""
    seen = [p.entity.entity_id for p in shot.placements if p.entity.entity_id in cast]
    if not seen:
        return shot.location.entity_id
    return seen[0] if len(set(seen)) == 1 else None


def worth_keeping(
    plan: MontagePlan, timeline: Timeline, cast: set[UUID], config: EnrichConfig
) -> list[Moment]:
    """For each entity, the shots that show it best (`character` and `place`, in order)."""
    shots = {i: (kept, shot) for kept in plan.kept for i, shot in kept.shots}
    found: dict[UUID, list[Moment]] = defaultdict(list)
    seen: set[UUID] = set()
    for cut in timeline.cuts:
        # What a person added, another take of a shot or its second half says nothing more.
        if cut.shot_id is None or cut.shot_id in seen or cut.shot_id not in shots:
            continue
        kept, shot = shots[cut.shot_id]
        if cut.take_id != kept.take.id or not cut.moves:
            continue
        seen.add(cut.shot_id)
        entity_id = alone(shot, cast)
        if entity_id is not None:
            at_s = (cut.start + cut.frames * cut.speed / 2) / timeline.fps
            if cut.seconds:
                at_s = min(at_s, cut.seconds - 1 / timeline.fps)
            found[entity_id].append(Moment(entity_id, kept, shot, cut, at_s))
    chosen = []
    for entity_id, moments in found.items():
        best = config.character if entity_id in cast else config.place
        moments = [m for m in moments if m.shot.camera.framing in best]
        moments.sort(key=lambda m: best.index(m.shot.camera.framing))  # stable: the film's order
        chosen += moments[: config.per_entity]
    return chosen


class Enrichment:
    def __init__(self, deps: StudioDeps) -> None:
        if deps.production is None or deps.capsules is None or deps.ui is None:
            raise ConfigError("the production's configuration was not given to this process")
        self.deps = deps
        self.config = deps.production.enrich

    async def propose(self, episode_id: UUID) -> list[UUID]:
        """The candidates of an episode: the ids of the references. Asked twice, it finds the
        ones it made."""
        media = self.deps.media
        if media is None:
            raise ConfigError("FFmpeg is not available in this process")
        service = self.deps.montage()
        async with self.deps.db.session() as s:
            view = await service.view(s, episode_id)
            plan, montage = view.plan, view.montage
            if montage is None:
                return []
            ids = {p.entity.entity_id for k in plan.kept for _, x in k.shots for p in x.placements}
            e = models.Entity
            cast = set(await s.scalars(select(e.id).where(e.id.in_(ids), e.kind.in_(PERSON_KINDS))))
        moments = worth_keeping(plan, montage.timeline, cast, self.config)
        made: list[UUID] = []
        with tempfile.TemporaryDirectory(prefix="enrich-") as tmp:
            clips: dict[str, Path] = {}
            for n, moment in enumerate(moments):
                clip = moment.kept.clip
                if clip.sha256 not in clips:
                    clips[clip.sha256] = Path(tmp) / f"clip-{n}.mp4"
                    await self.deps.store.download(clip.storage_key, clips[clip.sha256])
                image = await media.frame(
                    clips[clip.sha256], Path(tmp) / f"{n}.png", at_s=moment.at_s
                )
                async with self.deps.db.session() as s:
                    item = await self._candidate(s, plan, moment, image.read_bytes())
                if item is not None:
                    made.append(item)
        log.info("episode.enriched", episode_id=str(episode_id), seen=len(moments), kept=len(made))
        return made

    async def _candidate(
        self, s: AsyncSession, plan: MontagePlan, moment: Moment, data: bytes
    ) -> UUID | None:
        origin = moment.origin(plan)
        asset = (
            await self.deps.assets(s).put(data, mime="image/png", meta={"frame_of": origin})
        ).asset
        capsules = CapsuleService(s)
        ci = models.CapsuleItem
        known = await s.scalar(
            select(ci.id).where(ci.entity_id == moment.entity_id, ci.asset_id == asset.id).limit(1)
        )
        if known is not None:  # proposed already, or refused since: it is not proposed again
            return None
        score = await self._likeness(s, moment.entity_id, asset.id)
        if score is not None and score < self.config.min_identity:
            log.info("enrich.drifted", entity_id=str(moment.entity_id), score=score, **origin)
            return None
        item = await capsules.add(
            moment.entity_id,
            asset.id,
            role="view",
            actor=BY,
            attrs={"framing": moment.shot.camera.framing.value, FROM_TAKE: origin},
        )
        if score is not None:
            item.scores = {"identity": score}
        return item.id

    async def _likeness(self, s: AsyncSession, entity_id: UUID, asset_id: UUID) -> float | None:
        """How close the image is to the official references; None: nobody can say."""
        assert self.deps.capsules is not None and self.deps.ui is not None
        if self.deps.embedder is None:
            return None
        check = await IdentityService(
            s,
            store=self.deps.store,
            capsules=self.deps.capsules,
            embedder=self.deps.embedder,
            budget=self.deps.guard,
            confirm_above_usd=self.deps.ui.confirm_above_usd,
        ).compare(entity_id, [asset_id])
        return check.scores[0].identity if check.scores else None


__all__ = ["Enrichment", "alone", "worth_keeping"]
