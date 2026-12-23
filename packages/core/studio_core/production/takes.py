"""The takes of a clip (docs/plan.md 13; tickets M5-02 and M5-03, ADR 0014).

    open      a take and its generation, priced on the request of the moment
    step      what the clip needs now, read from its last take: GenerateUnitWorkflow asks this
              between two steps, so a restarted worker carries on from the database
    perceiving, perceived   the clip is stored, then read (`production/perceive.py`): its last
              image is kept for the clip that continues it
    choose    a person keeps this take: its shots are approved, the others are set aside
    refuse    a person does not want it

A clip is made once per launch: `generation_units.launched_key` holds the key it was launched
with. A take that fails for good takes that mark away, so that nothing is paid for again
without a person (or the Autopilot inside its budget) launching it.
"""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.buildgraph import BuildGraph, last_frame_node
from studio_core.config import TakesConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.generation import GenerationUnitIR
from studio_core.lab.generations import GenerationService
from studio_core.lab.jobs import announce
from studio_core.lab.orchestration import UnitStep
from studio_core.logging import get_logger
from studio_core.media import MediaTools
from studio_core.perception.speech import Transcriber
from studio_core.production.compile import CompiledUnit, EpisodeCompiler
from studio_core.production.perceive import price_of_hearing
from studio_core.production.take_state import UNDER_WAY, TakeStatus, move

log = get_logger("production.takes")

BLOCKED = "Une référence manque à ce clip : corrigez ses références, puis lancez-le de nouveau"


@dataclass(frozen=True)
class ClipLaunch:
    """The clips a launch makes, as they are now, and what they cost."""

    clips: list[CompiledUnit]
    usd: Decimal
    instruction: str = ""


@dataclass(frozen=True)
class ToPerceive:
    """A stored clip to read (`production/perceive.py`), out of any transaction."""

    take_id: UUID
    episode_id: UUID
    clip: models.Asset
    unit: GenerationUnitIR


@dataclass(frozen=True)
class _Owner:
    """What a take belongs to."""

    unit: models.GenerationUnit
    episode: models.Episode
    universe_id: UUID


class TakeService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        assets: AssetService,
        generations: GenerationService,
        compiler: EpisodeCompiler,
        config: TakesConfig,
        media: MediaTools | None = None,
        transcriber: Transcriber | None = None,
    ) -> None:
        self.session = session
        self.assets = assets
        self.generations = generations
        self.compiler = compiler
        self.config = config
        self.media = media
        self.transcriber = transcriber
        self.graph = BuildGraph(session)

    # ------------------------------------------------------------------ reading
    async def get(self, take_id: UUID, *, lock: bool = False) -> models.Take:
        stmt = select(models.Take).where(models.Take.id == take_id)
        found = await self.session.scalar(stmt.with_for_update(key_share=True) if lock else stmt)
        if found is None:
            raise NotFound(f"take {take_id} not found")
        return found

    async def of_units(self, unit_ids: Sequence[UUID]) -> dict[UUID, list[models.Take]]:
        """Their takes, newest first."""
        t = models.Take
        rows = await self.session.scalars(
            select(t).where(t.unit_id.in_(unit_ids)).order_by(t.created_at.desc(), t.id.desc())
        )
        found: dict[UUID, list[models.Take]] = {i: [] for i in unit_ids}
        for row in rows:
            found[row.unit_id].append(row)
        return found

    async def waiting(self, unit_ids: Sequence[UUID]) -> list[UUID]:
        """The generations of these clips that were never asked for yet."""
        t, g = models.Take, models.Generation
        rows = await self.session.scalars(
            select(g.id)
            .join(t, t.generation_id == g.id)
            .where(t.unit_id.in_(unit_ids), g.status == "queued")
            .order_by(g.created_at)
        )
        return list(rows)

    async def clip(self, take: models.Take) -> models.Asset | None:
        """The video of a take, once it is stored."""
        o, a = models.GenerationOutput, models.Asset
        found: models.Asset | None = await self.session.scalar(
            select(a)
            .join(o, o.asset_id == a.id)
            .where(o.generation_id == take.generation_id)
            .order_by(o.index)
            .limit(1)
        )
        return found

    async def _owner(self, unit_id: UUID, *, lock: bool = False) -> _Owner:
        u, ep, se = models.GenerationUnit, models.Episode, models.Series
        if lock:
            await self.session.scalar(
                select(u.id).where(u.id == unit_id).with_for_update(key_share=True)
            )
        row = (
            await self.session.execute(
                select(u, ep, se.universe_id)
                .join(ep, ep.id == u.episode_id)
                .join(se, se.id == ep.series_id)
                .where(u.id == unit_id)
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
        if row is None:
            raise NotFound(f"generation unit {unit_id} not found")
        return _Owner(row[0], row[1], row[2])

    async def _move(self, owner: _Owner, take: models.Take, to: TakeStatus) -> None:
        await move(
            self.session, take, to, universe_id=owner.universe_id, episode_id=owner.episode.id
        )

    # ------------------------------------------------------------------ launching
    async def plan(
        self,
        episode_id: UUID,
        unit_ids: Sequence[UUID] | None = None,
        *,
        instruction: str = "",
        only_ready: bool = False,
    ) -> ClipLaunch:
        """What a launch would make. Without `unit_ids`: every clip that has none for its request
        of the moment. With them: these, again. A clip under way is left alone. `only_ready` skips
        those that lack a reference instead of refusing."""
        compiled = await self.compiler.compile(episode_id)
        known = await self.of_units([c.row.id for c in compiled])
        if unit_ids is not None and (unknown := set(unit_ids) - {c.row.id for c in compiled}):
            raise NotFound(f"generation unit {sorted(unknown, key=str)[0]} is not in this episode")
        clips = []
        for clip in compiled:
            takes = known[clip.row.id]
            launched = clip.row.launched_key != "" and clip.row.launched_key == clip.row.cache_key
            if takes and takes[0].status in (*UNDER_WAY, "provider_failed"):
                continue
            if unit_ids is None:
                current = any(
                    t.cache_key == clip.row.cache_key and t.status in ("needs_review", "accepted")
                    for t in takes
                )
                if clip.row.status == "approved" or launched or current:
                    continue
            elif clip.row.id not in unit_ids:
                continue
            if clip.plan.blocking and only_ready:
                continue
            if clip.plan.blocking:
                raise InvalidInput(BLOCKED, field="references", unit_id=str(clip.row.id))
            clips.append(clip)
        priced = [
            await self.generations.price(self.compiler.asked(c.spec, instruction)) for c in clips
        ]
        heard = [price_of_hearing(self.transcriber, c.unit) for c in clips]
        usd = sum((p.usd for p in priced), Decimal(0)) + sum(heard, Decimal(0))
        return ClipLaunch(clips, usd, instruction)

    async def launch(self, asked: ClipLaunch, *, created_by: str) -> None:
        """Their takes, waiting for their turn. A clip that carries on from another one waits
        until that one is chosen: it starts from its last image."""
        rows = await self.compiler.units(asked.clips[0].row.episode_id) if asked.clips else []
        status = {row.key: row.status for row in rows}
        known = await self.of_units([c.row.id for c in asked.clips])
        for clip in asked.clips:
            before = clip.unit.previous_unit_id
            seen = any(t.cache_key == clip.row.cache_key for t in known[clip.row.id])
            if before is None or status.get(before) == "approved" or seen:
                await self.open(clip, created_by=created_by, instruction=asked.instruction)
            else:
                clip.row.launched_key = clip.row.cache_key
                clip.row.status = "generating"
                await self._shots(clip.row, "generating")
        await self.session.flush()
        log.info("clips.launched", clips=len(asked.clips), by=created_by)

    # ------------------------------------------------------------------ making
    async def open(
        self, compiled: CompiledUnit, *, created_by: str, instruction: str = ""
    ) -> models.Take:
        """A new take of a clip, on its request of the moment and what the person asks of this
        one. It is launched by the workflow."""
        if compiled.plan.blocking:
            raise InvalidInput(BLOCKED, field="references", unit_id=str(compiled.row.id))
        owner = await self._owner(compiled.row.id, lock=True)
        priced = await self.generations.price(self.compiler.asked(compiled.spec, instruction))
        generation = await self.generations.create_in_episode(
            owner.episode,
            owner.universe_id,
            priced,
            created_by=created_by,
            instruction=" ".join(instruction.split()),
        )
        take = models.Take(
            unit_id=owner.unit.id,
            generation_id=generation.id,
            operator="generate",
            status="queued",
            cache_key=compiled.row.cache_key,
        )
        self.session.add(take)
        owner.unit.launched_key = compiled.row.cache_key
        owner.unit.status = "generating"
        await self._shots(owner.unit, "generating")
        await self.session.flush()
        await self.session.refresh(take)
        await announce(self.session, [generation])
        log.info("take.opened", take_id=str(take.id), unit_id=str(owner.unit.id))
        return take

    async def step(self, unit_id: UUID, *, cancel: bool = False) -> UnitStep:
        """What the clip needs now."""
        owner = await self._owner(unit_id, lock=True)
        take = await self._last(unit_id)
        if cancel:
            return await self._stop(owner, take)
        if take is None or (
            take.status not in ("queued", "submitted", "running", "stored", "perceiving")
            and take.status != "provider_failed"
            and self._to_make(owner.unit, take)
        ):
            if owner.unit.launched_key != owner.unit.cache_key or not owner.unit.launched_key:
                return UnitStep("end", outcome="not_launched")
            compiled = await self.compiler.compile_unit(unit_id)
            take = await self.open(compiled, created_by="agent:episode")
        if take.status == "provider_failed":
            take = await self._again(owner, take)
        match take.status:
            case "queued" | "submitted" | "running":
                return UnitStep("generate", str(take.id), str(take.generation_id))
            case "stored" | "perceiving":
                return UnitStep("perceive", str(take.id), str(take.generation_id))
            case _:
                if take.status in ("abandoned", "budget_blocked"):
                    await self._failed(owner)
                return UnitStep("end", str(take.id), str(take.generation_id), take.status)

    @staticmethod
    def _to_make(unit: models.GenerationUnit, take: models.Take) -> bool:
        """Launched on another request than the one its last take answered."""
        return (
            unit.launched_key != ""
            and unit.launched_key == unit.cache_key
            and take.cache_key != unit.cache_key
        )

    async def _last(self, unit_id: UUID) -> models.Take | None:
        t = models.Take
        found: models.Take | None = await self.session.scalar(
            select(t)
            .where(t.unit_id == unit_id)
            .order_by(t.created_at.desc(), t.id.desc())
            .limit(1)
            .with_for_update(key_share=True)
        )
        return found

    async def _again(self, owner: _Owner, take: models.Take) -> models.Take:
        """A provider failure: the same take asked again if that may help, else given up."""
        generation = await self.generations.get(take.generation_id, lock=True)
        failure = generation.error or {}
        if failure.get("retryable") and generation.attempts < self.config.max_attempts:
            generation.status = "queued"
            generation.provider_job_id = generation.submitted_at = generation.finished_at = None
            generation.error = None
            await self._move(owner, take, "queued")
            log.info("take.again", take_id=str(take.id), attempts=generation.attempts)
        else:
            await self._move(owner, take, "abandoned")
        return take

    async def _failed(self, owner: _Owner) -> None:
        owner.unit.launched_key = ""
        owner.unit.status = "failed"
        await self._shots(owner.unit, "animatic_ok")

    async def _stop(self, owner: _Owner, take: models.Take | None) -> UnitStep:
        """Cancelled: what waits is given up; a clip already asked for finishes."""
        if take is not None and take.status in ("provider_failed", "budget_blocked"):
            await self._move(owner, take, "abandoned")
        if take is None or take.status == "abandoned":
            owner.unit.launched_key = ""
            owner.unit.status = "pending"
            await self._shots(owner.unit, "animatic_ok")
        if take is not None and take.status in ("stored", "perceiving"):
            return UnitStep("perceive", str(take.id), str(take.generation_id))
        return UnitStep("end", outcome="cancelled")

    async def perceiving(self, take_id: UUID) -> ToPerceive | str:
        """The clip is stored: what there is to read, or the state of a take already read."""
        take = await self.get(take_id, lock=True)
        if take.status not in ("stored", "perceiving"):
            return take.status
        owner = await self._owner(take.unit_id)
        if take.status == "stored":
            await self._move(owner, take, "perceiving")
        clip = await self.clip(take)
        if clip is None:  # pragma: no cover - a stored take has a clip
            raise InvalidStateTransition(f"take {take_id} has no clip")
        unit = GenerationUnitIR.model_validate(owner.unit.unit_ir)
        return ToPerceive(take.id, owner.episode.id, clip, unit)

    async def perceived(self, take_id: UUID) -> str:
        """The clip is read: keep its last image, then say what happens to it."""
        take = await self.get(take_id, lock=True)
        if take.status != "perceiving":
            return take.status
        owner = await self._owner(take.unit_id)
        clip = await self.clip(take)
        assert clip is not None
        await self.last_frame(clip)
        await self._move(owner, take, "needs_review")
        owner.unit.status = "needs_review"
        await self._shots(owner.unit, "needs_review")
        await self.session.flush()
        return take.status

    async def last_frame(self, clip: models.Asset) -> UUID | None:
        """The last image of a clip, which the clip that carries on from it starts with."""
        node = last_frame_node(clip.sha256)
        if known := (await self.graph.lookup([node.key])).get(node.key):
            return known
        if self.media is None:
            return None
        with tempfile.TemporaryDirectory(prefix="take-") as tmp:
            source = Path(tmp) / "clip.mp4"
            await self.assets.store.download(clip.storage_key, source)
            fps = clip.fps or 24
            at_s = max((clip.duration_ms or 0) / 1000 - 1.5 / float(fps), 0)
            image = await self.media.frame(source, Path(tmp) / "last.png", at_s=at_s)
            stored = await self.assets.put(
                image.read_bytes(), mime="image/png", meta={"last_frame_of": str(clip.id)}
            )
        await self.graph.made(node, stored.asset.id)
        return stored.asset.id

    # ------------------------------------------------------------------ choosing
    async def choose(self, take_id: UUID, *, reviewer: str, note: str | None = None) -> models.Take:
        """Keep this take: the clip of its shots from now on. The person may prefer an older
        version of the clip, or come back to one they had set aside."""
        take = await self.get(take_id, lock=True)
        owner = await self._owner(take.unit_id, lock=True)
        clip = await self.clip(take)
        if clip is None:
            raise InvalidStateTransition("Ce clip n’est pas encore prêt")
        if take.status == "accepted":
            return take
        await self._move(owner, take, "accepted")
        t = models.Take
        others = await self.session.scalars(
            select(t)
            .where(
                t.unit_id == take.unit_id,
                t.id != take.id,
                t.status.in_(("accepted", "needs_review", "stored")),
            )
            .with_for_update(key_share=True)
        )
        for other in others:
            await self._move(owner, other, "superseded")
        owner.unit.status = "approved"
        await self.session.execute(
            update(models.Shot)
            .where(models.Shot.id.in_(owner.unit.shot_ids))
            .values(status="approved", approved_take_id=take.id)
        )
        await self.graph.fill(owner.unit.cache_key, clip.id)
        self.session.add(
            models.Review(
                item_type="take", item_id=take.id, verdict="accept", note=note, reviewer=reviewer
            )
        )
        await self.session.flush()
        await self.last_frame(clip)
        await self._carry_on(owner)
        log.info("take.accepted", take_id=str(take.id), by=reviewer)
        return take

    async def _carry_on(self, owner: _Owner) -> None:
        """The clips that start from the last image of this one now have it: their request
        changes, and what was launched with them stays launched."""
        u = models.GenerationUnit
        rows = await self.session.scalars(
            select(u).where(
                u.episode_id == owner.episode.id,
                u.unit_ir["previous_unit_id"].astext == owner.unit.key,
            )
        )
        for row in rows:
            launched = row.launched_key != "" and row.launched_key == row.cache_key
            await self.compiler.compile_unit(row.id)
            if launched:
                row.launched_key = row.cache_key
        await self.session.flush()

    async def refuse(
        self, take_id: UUID, *, reviewer: str, reasons: Sequence[str] = (), note: str | None = None
    ) -> models.Take:
        """Set a take aside. The clip waits for another one, or for another choice."""
        take = await self.get(take_id, lock=True)
        owner = await self._owner(take.unit_id, lock=True)
        was_chosen = take.status == "accepted"
        await self._move(owner, take, "rejected")
        if was_chosen:
            await self.graph.forget(owner.unit.cache_key)
        await self.session.execute(
            update(models.Shot)
            .where(models.Shot.approved_take_id == take.id)
            .values(approved_take_id=None)
        )
        waiting = await self.session.scalar(
            select(func.count())
            .select_from(models.Take)
            .where(models.Take.unit_id == take.unit_id, models.Take.status == "needs_review")
        )
        if was_chosen or not waiting:
            owner.unit.status = "needs_review" if waiting else "pending"
            await self._shots(owner.unit, "needs_review" if waiting else "animatic_ok")
            if not waiting:
                owner.unit.launched_key = ""
        self.session.add(
            models.Review(
                item_type="take",
                item_id=take.id,
                verdict="reject",
                reasons=list(reasons),
                note=note,
                reviewer=reviewer,
            )
        )
        await self.session.flush()
        log.info("take.refused", take_id=str(take.id), by=reviewer)
        return take

    async def _shots(self, unit: models.GenerationUnit, status: str) -> None:
        """The state of the shots of a clip that has no approved take."""
        await self.session.execute(
            update(models.Shot)
            .where(models.Shot.id.in_(unit.shot_ids), models.Shot.approved_take_id.is_(None))
            .values(status=status)
        )


def continues(unit: models.GenerationUnit) -> str | None:
    """The key of the clip this one carries on from."""
    return GenerationUnitIR.model_validate(unit.unit_ir).previous_unit_id


__all__ = ["BLOCKED", "ClipLaunch", "TakeService", "ToPerceive", "continues"]
