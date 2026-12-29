"""The takes of a clip (docs/plan.md 13; tickets M5-02 and M5-03, ADR 0014).

    open      a take and its generation, priced on the request of the moment
    step      what the clip needs now, read from its last take: GenerateUnitWorkflow asks this
              between two steps, so a restarted worker carries on from the database
    perceiving, perceived   the clip is stored, then read (`production/perceive.py`): its last
              image is kept for the clip that continues it, and its checks say what follows
    open_repair   a take that repairs another one (`production/repairs.py`)
    open_adopted  a take from a video of the Lab (`production/adoption.py`)
    choose    a person keeps this take: its shots are approved, the others are set aside
    refuse    a person does not want it

A clip is made once per launch: `generation_units.launched_key` holds the key it was launched
with. A take that fails for good takes that mark away, so that nothing is paid for again
without a person (or the Autopilot inside its budget) launching it.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.buildgraph import BuildGraph, last_frame_node
from studio_core.config import TakesConfig, VerdictConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.generation import GenerationUnitIR
from studio_core.lab.generations import GenerationService, Priced
from studio_core.lab.jobs import announce
from studio_core.lab.orchestration import UnitStep
from studio_core.learning.service import confidence_curve
from studio_core.logging import get_logger
from studio_core.media import MediaTools
from studio_core.perception.speech import Transcriber
from studio_core.perception.verdict import Report, audited, blocks
from studio_core.production.compile import CompiledUnit, EpisodeCompiler
from studio_core.production.perceive import price_of_hearing
from studio_core.production.pictures import output_files
from studio_core.production.recipe import Recipe
from studio_core.production.repair_plan import RepairOperator
from studio_core.production.take_state import UNDER_WAY, TakeStatus, move, told

log = get_logger("production.takes")

CHECKS = "agent:qc"  # who keeps a clip in Autopilot, when its checks are good
BLOCKED = "Une référence manque à ce clip : corrigez ses références, puis lancez-le de nouveau"


@dataclass(frozen=True)
class ClipLaunch:
    """The clips a launch makes, as they are now, and what they cost."""

    clips: list[CompiledUnit]
    usd: Decimal
    instruction: str = ""


@dataclass(frozen=True)
class ToPerceive:
    """A stored clip to read (`production/perceive.py`), out of any transaction. With a
    `recipe`, `clip` is what the repair made: a part, to put back in the clip it repairs."""

    take_id: UUID
    episode_id: UUID
    clip: models.Asset
    unit: GenerationUnitIR
    recipe: Recipe | None = None
    depth: int = 0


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
        verdict: VerdictConfig | None = None,
        judging: Callable[[float], Decimal] = lambda seconds: Decimal(0),
    ) -> None:
        self.session = session
        self.assets = assets
        self.generations = generations
        self.compiler = compiler
        self.config = config
        self.media = media
        self.transcriber = transcriber
        self.verdict = verdict
        self.judging = judging  # what checking a clip of so many seconds costs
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
        """The video of a take, once it is whole."""
        return (await self.clips([take])).get(take.id)

    async def clips(self, takes: Sequence[models.Take]) -> dict[UUID, models.Asset]:
        """The videos of these takes, by take. A repair that made a part of a clip has none until
        the part is back in its place."""
        a = models.Asset
        put = [t.clip_asset_id for t in takes if t.clip_asset_id is not None]
        whole = {r.id: r for r in await self.session.scalars(select(a).where(a.id.in_(put)))}
        plain = [t.generation_id for t in takes if t.recipe is None and t.clip_asset_id is None]
        made = await output_files(self.session, plain)
        return {
            t.id: clip
            for t in takes
            if (
                clip := whole.get(t.clip_asset_id) if t.clip_asset_id else made.get(t.generation_id)
            )
            and (t.clip_asset_id is not None or t.recipe is None)
        }

    async def cuts(self, take: models.Take, shot_ids: Sequence[UUID]) -> tuple[float, ...]:
        """When each shot of the clip starts, once a change of image was seen in it. Nothing
        otherwise: the shots are then where they were asked."""
        c = models.QcCheck
        rows = await self.session.execute(
            select(c.shot_id, c.t_start_ms, c.passed).where(
                c.take_id == take.id, c.check_type == "shot"
            )
        )
        found = {shot_id: (start or 0, seen) for shot_id, start, seen in rows}
        if not all(i in found for i in shot_ids) or not any(found[i][1] for i in shot_ids[1:]):
            return ()
        return tuple(found[i][0] / 1000 for i in shot_ids)

    async def action_ends(self, takes: Collection[UUID]) -> dict[tuple[UUID, UUID], float]:
        """When the gesture of each shot is over in its clip, by take and shot, where Claude saw
        one to finish (TM-05). Nothing of a clip checked before this was asked."""
        c = models.QcCheck
        rows = await self.session.execute(
            select(c.take_id, c.shot_id, c.t_end_ms).where(
                c.take_id.in_(takes), c.check_type == "action", c.t_end_ms.is_not(None)
            )
        )
        return {(take, shot): end / 1000 for take, shot, end in rows if shot and end is not None}

    def checking_usd(self, unit: GenerationUnitIR) -> Decimal:
        """What reading a clip costs once it is made: its words, and its checks."""
        return price_of_hearing(self.transcriber, unit) + self.judging(unit.duration_s)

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
        those that lack a reference instead of refusing. A clip made again is asked for as clips
        are now, of the model in force (`renewed`)."""
        compiled = await self.compiler.compile(episode_id)
        known = await self.of_units([c.row.id for c in compiled])
        if unit_ids is not None and (unknown := set(unit_ids) - {c.row.id for c in compiled}):
            raise NotFound(f"generation unit {sorted(unknown, key=str)[0]} is not in this episode")
        wanted = []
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
            wanted.append(clip)
        clips = []
        for asked in await self.compiler.renewed(wanted):
            if asked.plan.blocking and only_ready:
                continue
            if asked.plan.blocking:
                raise InvalidInput(BLOCKED, field="references", unit_id=str(asked.row.id))
            clips.append(asked)
        priced = [
            await self.generations.price(self.compiler.asked(c.spec, instruction)) for c in clips
        ]
        checked = [self.checking_usd(c.unit) for c in clips]
        usd = sum((p.usd for p in priced), Decimal(0)) + sum(checked, Decimal(0))
        return ClipLaunch(clips, usd, instruction)

    async def launch(self, asked: ClipLaunch, *, created_by: str) -> None:
        """Their takes, waiting for their turn. A clip that carries on from another one waits
        until that one is chosen: it starts from its last image."""
        rows = await self.compiler.units(asked.clips[0].row.episode_id) if asked.clips else []
        status = {row.key: row.status for row in rows}
        known = await self.of_units([c.row.id for c in asked.clips])
        for planned in asked.clips:
            # Filmed again, a clip is asked for the way clips are now, of the model in force: its
            # request changes, and the versions there are keep their own (ST-37, ST-51).
            clip = planned
            if not planned.written:
                clip = await self.compiler.compile_unit(planned.row.id, renew=True)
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
            and take.status not in ("provider_failed", "failed_qc")
            and await self._to_make(owner.unit)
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
            case "failed_qc":
                return UnitStep("repair", str(take.id), str(take.generation_id))
            case _:
                if take.status in ("abandoned", "budget_blocked"):
                    await self._failed(owner, take)
                return UnitStep("end", str(take.id), str(take.generation_id), take.status)

    async def _to_make(self, unit: models.GenerationUnit) -> bool:
        """Launched on a request none of its takes answered."""
        if unit.launched_key == "" or unit.launched_key != unit.cache_key:
            return False
        t = models.Take
        answered = select(t.id).where(t.unit_id == unit.id, t.cache_key == unit.cache_key)
        return await self.session.scalar(answered.limit(1)) is None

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

    async def _failed(self, owner: _Owner, take: models.Take) -> None:
        if take.parent_take_id is not None:  # a repair that failed leaves what it repaired
            await self._back(owner, take, succeeded=None)
            await self._as_before(owner)
            return
        owner.unit.launched_key = ""
        owner.unit.status = "failed"
        await self._shots(owner.unit, "animatic_ok")

    async def _stop(self, owner: _Owner, take: models.Take | None) -> UnitStep:
        """Cancelled: what waits is given up; a clip already asked for finishes."""
        if take is not None and take.status in ("provider_failed", "budget_blocked"):
            await self._move(owner, take, "abandoned")
        if take is not None and take.status == "failed_qc":
            await self._to_review(owner, take)
        if take is not None and take.parent_take_id and take.status == "abandoned":
            await self._failed(owner, take)
            return UnitStep("end", outcome="cancelled")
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
        recipe = None
        if clip is None and take.recipe is not None:
            recipe = Recipe.model_validate(take.recipe)
            clip = (await output_files(self.session, [take.generation_id])).get(take.generation_id)
        if clip is None:  # pragma: no cover - a stored take has a clip
            raise InvalidStateTransition(f"take {take_id} has no clip")
        unit = GenerationUnitIR.model_validate(owner.unit.unit_ir)
        spec = (await self.generations.get(take.generation_id)).spec
        if take.recipe is None and (seconds := (spec.get("params") or {}).get("duration")):
            # As long as it was asked for: another model may film the clip since (ST-51).
            unit = unit.model_copy(update={"duration_s": seconds})
        return ToPerceive(take.id, owner.episode.id, clip, unit, recipe, take.repair_depth)

    async def assembled(self, take_id: UUID, asset_id: UUID) -> models.Asset:
        """A part made again is back in its clip."""
        take = await self.get(take_id, lock=True)
        take.clip_asset_id = asset_id
        await self.session.flush()
        return await self.session.get_one(models.Asset, asset_id)

    async def perceived(self, take_id: UUID, report: Report | None = None) -> str:
        """The clip is read: keep its last image and what its checks found, then say what
        happens to it. A person decides, except in Autopilot: a clip the studio is sure of is
        kept, one with a defect that counts is repaired."""
        take = await self.get(take_id, lock=True)
        if take.status != "perceiving":
            return take.status
        owner = await self._owner(take.unit_id, lock=True)
        clip = await self.clip(take)
        assert clip is not None
        await self.last_frame(clip)
        if report is not None:
            await self._write(owner, take, report)
        await self._back(owner, take, succeeded=await self._repaired(take, report))
        to = self._says(owner, take, report)
        if to == "accepted" and await self._noted(take):
            to = "needs_review"  # it answers a person's note: they say whether it is right
        if to == "accepted":
            await self.choose(take_id, reviewer=CHECKS)
            return take.status
        if to == "failed_qc":
            await self._move(owner, take, "failed_qc")
        else:
            await self._to_review(owner, take)
        return take.status

    def _says(self, owner: _Owner, take: models.Take, report: Report | None) -> TakeStatus:
        config = self.verdict
        if owner.episode.mode != "autopilot" or config is None or report is None:
            return "needs_review"
        if any(blocks(f.code, f.severity, f.confidence, config) for f in report.faults):
            return "failed_qc"
        sure = take.take_confidence is not None and take.take_confidence >= config.accept_at
        return "accepted" if sure and not audited(take.id, config.audit) else "needs_review"

    async def _to_review(self, owner: _Owner, take: models.Take) -> None:
        await self._move(owner, take, "needs_review")
        owner.unit.status = "needs_review"
        await self._shots(owner.unit, "needs_review")
        await self.session.flush()

    async def escalate(self, take_id: UUID) -> str:
        """The studio has no more repair for this clip: a person decides."""
        take = await self.get(take_id, lock=True)
        if take.status == "failed_qc":
            await self._to_review(await self._owner(take.unit_id, lock=True), take)
        return take.status

    async def _write(self, owner: _Owner, take: models.Take, report: Report) -> None:
        """The report of a take, once: read again, it replaces what was written."""
        c, d, sh = models.QcCheck, models.Defect, models.Shot
        await self.session.execute(delete(c).where(c.take_id == take.id))
        await self.session.execute(delete(d).where(d.take_id == take.id, d.origin == "perception"))
        rows = await self.session.execute(
            select(sh.key, sh.id).where(sh.id.in_(owner.unit.shot_ids))
        )
        ids = {key: shot_id for key, shot_id in rows}
        for w in report.windows:
            self.session.add(
                c(
                    take_id=take.id,
                    shot_id=ids.get(w.shot_id),
                    check_type="shot",
                    passed=w.cut_seen,
                    t_start_ms=round(w.start_s * 1000),
                    t_end_ms=round(w.end_s * 1000),
                )
            )
        for why in report.missing:
            self.session.add(c(take_id=take.id, check_type="missing", details={"why": why}))
        for check in report.checks:
            self.session.add(
                c(
                    take_id=take.id,
                    shot_id=ids.get(check.shot_id or ""),
                    check_type=check.kind,
                    entity_id=check.entity_id,
                    predicate_id=check.predicate_id,
                    score=check.score,
                    passed=check.passed,
                    t_start_ms=None if check.start_s is None else round(check.start_s * 1000),
                    t_end_ms=None if check.end_s is None else round(check.end_s * 1000),
                    details=check.details,
                )
            )
        for fault in report.faults:
            who = {"entity_id": str(fault.entity_id)} if fault.entity_id else {}
            self.session.add(
                d(
                    take_id=take.id,
                    shot_id=ids.get(fault.shot_id or ""),
                    code=fault.code.value,
                    severity=fault.severity,
                    confidence=fault.confidence,
                    t_start_ms=round(fault.start_s * 1000),
                    t_end_ms=round(fault.end_s * 1000),
                    description=fault.description,
                    evidence={**fault.evidence, **who, "fix": fault.fix},
                )
            )
        f = models.IdentityFigure
        await self.session.execute(delete(f).where(f.take_id == take.id))
        seen = {(x.entity_id, round(x.at_s * 1000)): x for x in report.figures}
        self.session.add_all(
            f(take_id=take.id, entity_id=who, at_ms=at, model=x.model, vector=list(x.vector))
            for (who, at), x in seen.items()
        )
        take.raw_confidence = take.take_confidence = report.confidence
        curve = await confidence_curve(self.session)
        if report.confidence is not None and curve is not None:
            take.take_confidence = curve(report.confidence)  # as sure as it was right so far
        await self.session.flush()

    # ------------------------------------------------------------------ repairing
    async def open_repair(
        self,
        take_id: UUID,
        *,
        operator: RepairOperator,
        priced: Priced,
        recipe: Recipe | None,
        cache_key: str | None,
        defect_ids: Sequence[UUID],
        instruction: str,
        chance: float,
        created_by: str,
    ) -> models.Take:
        """A take that repairs this one. What it repairs waits for it, unless a person had kept
        it: the episode keeps that clip until they choose the other one."""
        before = await self.get(take_id, lock=True)
        owner = await self._owner(before.unit_id, lock=True)
        last = await self._last(before.unit_id)
        if last is not None and last.id != take_id and last.status in UNDER_WAY:
            raise InvalidStateTransition("Une autre version de ce clip est en cours")
        generation = await self.generations.create_in_episode(
            owner.episode,
            owner.universe_id,
            priced,
            created_by=created_by,
            parent_generation_id=before.generation_id,
            instruction=instruction,
        )
        take = models.Take(
            unit_id=before.unit_id,
            generation_id=generation.id,
            parent_take_id=before.id,
            operator=operator,
            repair_depth=before.repair_depth + 1,
            status="queued",
            cache_key=cache_key or before.cache_key,
            recipe=None if recipe is None else recipe.model_dump(mode="json"),
        )
        self.session.add(take)
        await self.session.flush()
        self.session.add(
            models.Repair(
                defect_ids=list(defect_ids),
                operator=operator,
                instruction=instruction,
                input_take_id=before.id,
                output_take_id=take.id,
                predicted_success=chance,
                cost_usd=priced.usd,
            )
        )
        await self._defects(defect_ids, "repairing")
        if before.status not in ("accepted", "superseded"):
            await self._move(owner, before, "repairing")
        owner.unit.status = "generating"
        await self._shots(owner.unit, "generating")
        await self.session.flush()
        await self.session.refresh(take)
        await announce(self.session, [generation])
        log.info("take.repairing", take_id=str(take_id), by=str(take.id), operator=operator)
        return take

    async def open_adopted(
        self, unit_id: UUID, generation: models.Generation, clip: models.Asset, *, by: str
    ) -> models.Take:
        """A video of the Lab as a take of this clip: already stored, it is read like the others.
        It answers the clip as it is now, since a person says so."""
        owner = await self._owner(unit_id, lock=True)
        last = await self._last(unit_id)
        if last is not None and last.status in (*UNDER_WAY, "provider_failed"):
            raise InvalidStateTransition("Une autre version de ce clip est en cours")
        take = models.Take(
            unit_id=unit_id,
            generation_id=generation.id,
            operator="adopt",
            status="stored",
            cache_key=owner.unit.cache_key,
            clip_asset_id=clip.id,
        )
        self.session.add(take)
        owner.unit.launched_key = owner.unit.cache_key
        owner.unit.status = "generating"
        await self._shots(owner.unit, "generating")
        await self.session.flush()
        await self.session.refresh(take)
        await told(self.session, take, universe_id=owner.universe_id, episode_id=owner.episode.id)
        log.info("take.adopted", take_id=str(take.id), generation=str(generation.id), by=by)
        return take

    async def _defects(self, ids: Sequence[UUID], status: str) -> None:
        d = models.Defect
        await self.session.execute(update(d).where(d.id.in_(ids)).values(status=status))

    async def _repair_of(self, take: models.Take) -> models.Repair | None:
        if take.parent_take_id is None:
            return None
        r = models.Repair
        found: models.Repair | None = await self.session.scalar(
            select(r).where(r.output_take_id == take.id)
        )
        return found

    async def _repaired(self, take: models.Take, report: Report | None) -> bool | None:
        """What the repair was for is gone. None: nobody could tell, or it is no repair. What a
        person noted, only a person can say it is right (`_told`)."""
        repair = await self._repair_of(take)
        config = self.verdict
        if repair is None or report is None or report.confidence is None or config is None:
            return None
        d = models.Defect
        rows = await self.session.execute(
            select(d.code, models.Shot.key, d.origin)
            .outerjoin(models.Shot, models.Shot.id == d.shot_id)
            .where(d.id.in_(repair.defect_ids))
        )
        found = rows.all()
        targets = {(code, key) for code, key, _ in found}
        if any(
            (f.code.value, f.shot_id) in targets
            and blocks(f.code, f.severity, f.confidence, config)
            for f in report.faults
        ):
            return False
        return None if any(origin == "human" for *_, origin in found) else True

    async def _told(self, take: models.Take, *, right: bool) -> None:
        """A person says whether the repair of what they had noted is right."""
        repair = await self._repair_of(take)
        if repair is None or repair.succeeded is not None:
            return
        repair.succeeded = right
        await self._defects(repair.defect_ids, "fixed" if right else "open")

    async def _noted(self, take: models.Take) -> bool:
        """It repairs what a person noted."""
        repair, d = await self._repair_of(take), models.Defect
        if repair is None:
            return False
        found: bool | None = await self.session.scalar(
            select(exists().where(d.id.in_(repair.defect_ids), d.origin == "human"))
        )
        return bool(found)

    async def _back(self, owner: _Owner, take: models.Take, *, succeeded: bool | None) -> None:
        """A repair is over: how it went, and the clip it repairs can be chosen again."""
        repair = await self._repair_of(take)
        if repair is None or take.parent_take_id is None:
            return
        repair.succeeded = succeeded
        await self._defects(repair.defect_ids, "fixed" if succeeded else "open")
        before = await self.get(take.parent_take_id, lock=True)
        if before.status == "repairing":
            await self._move(owner, before, "needs_review")

    async def _as_before(self, owner: _Owner) -> None:
        """The state of a clip when a take of it is out: that of the takes it still has."""
        t = models.Take
        states = set(await self.session.scalars(select(t.status).where(t.unit_id == owner.unit.id)))
        if "needs_review" not in states and "accepted" in states:
            owner.unit.status = "approved"
        else:
            waiting = "needs_review" in states
            owner.unit.status = "needs_review" if waiting else "pending"
            await self._shots(owner.unit, "needs_review" if waiting else "animatic_ok")
        await self.session.flush()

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
        if take.status == "accepted" and owner.unit.status == "approved":
            return take
        if take.status != "accepted":  # else a newer version waited for a word: this one stays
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
        if reviewer != CHECKS:
            await self._told(take, right=True)
        self.session.add(
            models.Review(
                item_type="take",
                item_id=take.id,
                verdict="accept",
                note=note,
                was_audit=self._was_audit(owner, take),
                reviewer=reviewer,
            )
        )
        await self.session.flush()
        await self.last_frame(clip)
        await self._carry_on(owner)
        log.info("take.accepted", take_id=str(take.id), by=reviewer)
        return take

    def _was_audit(self, owner: _Owner, take: models.Take) -> bool:
        """The Autopilot would have kept it: a person looks at one in ten all the same."""
        config, sure = self.verdict, take.take_confidence
        if owner.episode.mode != "autopilot" or config is None or sure is None:
            return False
        return sure >= config.accept_at and audited(take.id, config.audit)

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
        await self._told(take, right=False)
        await self._as_before(owner)
        if owner.unit.status == "pending":
            owner.unit.launched_key = ""
        self.session.add(
            models.Review(
                item_type="take",
                item_id=take.id,
                verdict="reject",
                reasons=list(reasons),
                note=note,
                was_audit=self._was_audit(owner, take),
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
