"""The repairs of a clip (docs/plan.md 15; tickets M6-06 and M6-07, ADR 0016).

    options   what can fix a take, priced on the exact request, the best first
    launch    one of them, as a new take: a person's choice, or the Autopilot's
    decide    the Autopilot, on a clip that failed its checks: a repair, or a person

    edit             the clip changed by the model that films, on words
    trim_continue    its good beginning kept, its end made again from there
    regenerate_shot  one shot made alone, then put back in its place
    regenerate_unit  the whole clip made again, with what was wrong said
    redub            a line said again, over the same images

A repair never changes a take: it makes another one, which is read and checked like any clip.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import InvalidInput, StudioError
from studio_core.ir.generation import GenerationUnitIR, ReferencePackage
from studio_core.ir.lab import GenerationSpec, Region, SpecReference
from studio_core.lab.model_choice import ModelChoice
from studio_core.lab.references import scopes_of
from studio_core.logging import get_logger
from studio_core.perception.cuts import ShotWindow
from studio_core.perception.verdict import blocks, counts
from studio_core.post.render import Renderer
from studio_core.production.recipe import Recipe, seconds_of
from studio_core.production.repair_plan import (
    Clip,
    Found,
    RepairOperator,
    Step,
    choose,
    edit_words,
    options,
    success_rate,
)
from studio_core.production.script import episode_row
from studio_core.production.take_state import UNDER_WAY, WATCHABLE
from studio_core.providers.base import ModelCapabilities

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.repairs")
CONDUCTOR = "agent:episode"
CARRY_ON = "The video goes on without a cut: same people, same place, same light, same drawing."

_Key = tuple[RepairOperator, str | None, str | None]


@dataclass(frozen=True)
class RepairOption:
    """A repair a person can choose: what it fixes, how, and its price."""

    step: Step
    usd: Decimal  # its checks included
    chance: float  # how often this way works, as far as the studio knows
    recommended: bool = False


@dataclass(frozen=True)
class _Request:
    """What a repair asks its provider, and how the clip is whole again."""

    spec: GenerationSpec
    recipe: Recipe | None = None
    words: str = ""
    cache_key: str | None = None  # another one than the take's: the request of the moment


@dataclass(frozen=True)
class _Subject:
    """A take to repair, read from the database."""

    take: models.Take
    unit: models.GenerationUnit
    episode: models.Episode
    clip: models.Asset
    ir: GenerationUnitIR
    windows: list[ShotWindow]
    defects: list[Found]
    by: ModelChoice  # what filmed it, and how
    editor: ModelCapabilities | None  # what can change it: that model, or another one (ST-51)
    lines: Mapping[str, GenerationSpec]  # how each line is said, by the voice of its speaker

    @property
    def seconds(self) -> float:
        return (self.clip.duration_ms or 0) / 1000 or float(self.ir.duration_s)

    def as_clip(self) -> Clip:
        supports, durations = self.by.model.supports, self.by.model.duration_s
        assert durations is not None
        return Clip(
            seconds=self.seconds,
            shots=tuple(s.shot_id for s in self.ir.shots),
            min_s=durations.min,
            max_s=durations.max,
            edits=self.editor is not None,
            continues=supports.continue_,
            speaks=frozenset(self.lines),
        )

    def window(self, shot_id: str | None) -> ShotWindow:
        found = next((w for w in self.windows if w.shot_id == shot_id), None)
        return found or ShotWindow(shot_id or "", 0.0, self.seconds, False)


def key_of(step: Step) -> _Key:
    return step.operator, step.shot_id, step.line_id


class Repairs:
    def __init__(self, deps: StudioDeps) -> None:
        if deps.qc is None or deps.production is None:
            raise ValueError("the configuration of the checks was not given to this process")
        self.deps = deps
        self.qc = deps.qc
        self.limits = deps.production.takes
        self.post = deps.production.post

    # ------------------------------------------------------------------ what can be done
    async def options(
        self, s: AsyncSession, take_id: UUID, defect_ids: Sequence[UUID] | None = None
    ) -> list[RepairOption]:
        """Every repair possible for these defects, by default those still open; the best one
        first. Nothing when there is nothing to fix, or while the clip is being worked on."""
        subject = await self._subject(s, take_id)
        if subject is None:
            return []
        wanted = self._wanted(subject, defect_ids)
        if not wanted:
            return []
        clip, most = subject.as_clip(), self.qc.repair.max_fixes
        steps = options(wanted, clip, max_fixes=most)
        prices = await self._prices(s, subject, steps)
        chances = await self._chances(s)
        steps = [step for step in steps if key_of(step) in prices]
        best = choose(
            wanted,
            clip,
            price=lambda step: prices.get(key_of(step), Decimal("Infinity")),
            chance=lambda operator: chances[operator],
            max_fixes=most,
        )
        first = key_of(best.step) if best else None
        found = [
            RepairOption(step, prices[key_of(step)], chances[step.operator], key_of(step) == first)
            for step in steps
        ]
        if best is not None and best.step.operator != "edit":  # it may fix more than one way does
            found = [
                RepairOption(best.step, o.usd, o.chance, True) if o.recommended else o
                for o in found
            ]
        return sorted(found, key=lambda o: (not o.recommended, o.usd))

    def _wanted(self, subject: _Subject, defect_ids: Sequence[UUID] | None) -> list[Found]:
        if defect_ids is not None:
            known = {d.id: d for d in subject.defects}
            if unknown := [i for i in defect_ids if i not in known]:
                raise InvalidInput(f"defect {unknown[0]} is not one of this take", field="defects")
            return [known[i] for i in defect_ids]
        verdict = self.qc.verdict
        sure = [d for d in subject.defects if counts(d.code, d.confidence, verdict)]
        return [d for d in sure if d.severity in ("high", "blocker")] or [
            d for d in sure if d.severity == "medium"
        ]

    async def _subject(self, s: AsyncSession, take_id: UUID) -> _Subject | None:
        takes, compiler = self.deps.takes(s), self.deps.compiler(s)
        take = await takes.get(take_id)
        unit = await compiler.unit(take.unit_id)
        episode = await s.get_one(models.Episode, unit.episode_id)
        [last] = (await takes.of_units([unit.id]))[unit.id][:1]
        busy = last.status in (*UNDER_WAY, "provider_failed") and last.id != take.id
        clip = await takes.clip(take)
        if busy or clip is None or take.status not in WATCHABLE:
            return None
        if take.status in ("stored", "perceiving", "repairing"):
            return None
        ir = GenerationUnitIR.model_validate(unit.unit_ir)
        lines = [line for shot in ir.shots for line in shot.dialogue]
        said = await self.deps.storyboards(s).sounds(await episode_row(s, episode.id), lines)
        by = await self._filmed_with(s, take, unit, ir)
        seconds = (clip.duration_ms or 0) / 1000 or float(ir.duration_s)
        return _Subject(
            take=take,
            unit=unit,
            episode=episode,
            clip=clip,
            ir=ir,
            windows=await windows_of(s, take, ir),
            defects=await self._defects(s, take_id),
            by=by,
            editor=compiler.editor(by.model, seconds),
            lines={i: sound.spec for i, sound in said.items() if sound.spec is not None},
        )

    async def _filmed_with(
        self, s: AsyncSession, take: models.Take, unit: models.GenerationUnit, ir: GenerationUnitIR
    ) -> ModelChoice:
        """The model of the images of a take: the clip may have been filmed again by another one
        since. A line said again keeps the images of the take before it."""
        compiler, at = self.deps.compiler(s), take
        while True:
            made = await s.get_one(models.Generation, at.generation_id)
            if (found := compiler.filmed_with(made)) is not None:
                return found
            if at.parent_take_id is None:
                return await compiler.route_unit(ir, unit)
            at = await s.get_one(models.Take, at.parent_take_id)

    @staticmethod
    async def _defects(s: AsyncSession, take_id: UUID) -> list[Found]:
        d, sh = models.Defect, models.Shot
        rows = await s.execute(
            select(d, sh.key)
            .outerjoin(sh, sh.id == d.shot_id)
            .where(d.take_id == take_id, d.status == "open")
            .order_by(d.t_start_ms, d.code)
        )
        found = []
        for row, shot in rows:
            who = row.evidence.get("entity_id")
            found.append(
                Found(
                    id=row.id,
                    code=row.code,
                    severity=row.severity,
                    confidence=row.confidence,
                    start_s=row.t_start_ms / 1000,
                    end_s=row.t_end_ms / 1000,
                    description=row.description,
                    fix=str(row.evidence.get("fix") or ""),
                    shot_id=shot,
                    entity_id=UUID(str(who)) if who else None,
                    evidence=row.evidence,
                )
            )
        return found

    # ------------------------------------------------------------------ prices
    async def _prices(
        self, s: AsyncSession, subject: _Subject, steps: Sequence[Step]
    ) -> dict[_Key, Decimal]:
        """What each costs, reading the clip again included. A way whose request cannot be
        made (a reference is missing, the model refuses it) is not offered."""
        generations = self.deps.generations(s)
        again = self.deps.takes(s).checking_usd(subject.ir)
        prices: dict[_Key, Decimal] = {}
        whole = Step("regenerate_unit", tuple(subject.defects))
        for step in [*steps, whole]:
            if key_of(step) in prices:
                continue
            try:
                # An end made again costs its seconds, whatever file it carries on from.
                request = await self._request(s, subject, step, beginning=subject.clip.id)
                priced = (await generations.price(request.spec)).usd
            except StudioError as exc:
                log.info("repair.not_possible", operator=step.operator, why=exc.detail)
                continue
            prices[key_of(step)] = priced + again
        return prices

    async def _chances(self, s: AsyncSession) -> dict[RepairOperator, float]:
        """How often each operator worked."""
        r, config = models.Repair, self.qc.repair
        rows = await s.execute(
            select(r.operator, func.count().filter(r.succeeded.is_(True)), func.count())
            .where(r.succeeded.is_not(None))
            .group_by(r.operator)
        )
        known = {operator: (good, tried) for operator, good, tried in rows}
        ways: tuple[RepairOperator, ...] = (
            "edit",
            "trim_continue",
            "redub",
            "regenerate_shot",
            "regenerate_unit",
        )
        return {
            operator: success_rate(
                *known.get(operator, (0, 0)),
                known_after=config.known_after,
                unknown=config.unknown_success,
            )
            for operator in ways
        }

    # ------------------------------------------------------------------ requests
    async def _request(
        self,
        s: AsyncSession,
        subject: _Subject,
        step: Step,
        *,
        said: str = "",
        beginning: UUID | None = None,
    ) -> _Request:
        """The exact request of a repair. `said`: the person's own words, which come first."""
        compiler = self.deps.compiler(s)
        asked = " ".join(said.split()) or _wrong(step.defects)
        match step.operator:
            case "regenerate_unit":
                compiled = await compiler.compile_unit(subject.unit.id)
                [again] = await compiler.renewed([compiled])
                if again.plan.blocking:
                    raise InvalidInput("Une référence manque à ce clip", field="references")
                spec = compiler.asked(again.spec, asked)
                return _Request(spec, words=asked, cache_key=compiled.row.cache_key)
            case "regenerate_shot":
                window = subject.window(step.shot_id)
                _, plan, spec = await compiler.alone(
                    subject.unit.id, [step.shot_id or ""], window.seconds, by=subject.by
                )
                if plan.blocking:
                    raise InvalidInput("Une référence manque à ce plan", field="references")
                recipe = Recipe(
                    kind="splice",
                    source=subject.clip.id,
                    start_s=window.start_s,
                    end_s=min(window.end_s, subject.seconds),
                )
                return _Request(compiler.asked(spec, asked), recipe, asked)
            case "edit":
                words = f"{asked.rstrip(' .')}. Change nothing else." if said else ""
                return _Request(await self._edit(s, subject, step, words), words=asked)
            case "redub":
                spoken = subject.lines[step.line_id or ""]
                start, end = _when(step.defects)
                recipe = Recipe(
                    kind="dub",
                    source=subject.clip.id,
                    start_s=start,
                    end_s=min(end, subject.seconds),
                    tempo=self.qc.repair.tempo,
                    details={"line_id": step.line_id},
                )
                return _Request(spoken, recipe)
            case "trim_continue":
                if beginning is None:
                    raise InvalidInput("the beginning of the clip is not cut yet")
                spec = await self._carry_on(s, subject, step, beginning, said)
                return _Request(spec, Recipe(kind="join", source=beginning), asked)

    @staticmethod
    async def _edit(s: AsyncSession, subject: _Subject, step: Step, words: str) -> GenerationSpec:
        """The clip and what must change, with the official images of who it is about."""
        assert subject.editor is not None  # else no edit is offered (`Clip.edits`)
        about = {d.entity_id for d in step.defects if d.entity_id}
        package = ReferencePackage.model_validate(subject.unit.reference_package)
        items = [
            item
            for item in package.items
            if item.media == "image" and item.entity and item.entity.entity_id in about
        ][: subject.editor.max_ref_images]
        scopes = await scopes_of(s, [item.asset_id for item in items])
        shown = [
            SpecReference(item=item, source="auto", scope=scopes.get(item.asset_id, "temporary"))
            for item in items
        ]
        tags = ", ".join(f"@Image{n}" for n in range(1, len(shown) + 1))
        prompt = words or edit_words(step.defects)
        if tags:
            prompt += f" The reference images are {tags}."
        return GenerationSpec(
            media="video",
            operator="edit",
            backend_id=subject.editor.backend_id,
            prompt=prompt,
            references=shown,
            source_asset_id=subject.clip.id,
            region=_region(step.defects, subject.seconds),
        )

    async def _carry_on(
        self, s: AsyncSession, subject: _Subject, step: Step, beginning: UUID, said: str
    ) -> GenerationSpec:
        """What is left of the clip after its good beginning."""
        cut = step.cut_s or 0.0
        left = [w for w in subject.windows if w.end_s > cut + 0.05]
        compiler = self.deps.compiler(s)
        _, _, spec = await compiler.alone(
            subject.unit.id, [w.shot_id for w in left], step.missing_s, by=subject.by, tail=True
        )
        words = " ".join([CARRY_ON, *([said] if said else [])])
        return spec.model_copy(
            update={
                "operator": "continue",
                "source_asset_id": beginning,
                "prompt": f"{words}\n{spec.prompt}",
            }
        )

    # ------------------------------------------------------------------ launching
    async def launch(
        self,
        take_id: UUID,
        step: Step,
        *,
        by: str,
        said: str = "",
    ) -> UUID:
        """Opens the take of a repair; its workflow makes it. The take it makes."""
        beginning = await self._cut(take_id, step) if step.operator == "trim_continue" else None
        async with self.deps.db.session() as s:
            subject = await self._subject(s, take_id)
            if subject is None:
                raise InvalidInput("Ce clip est déjà en cours de réparation", field="take")
            request = await self._request(s, subject, step, said=said, beginning=beginning)
            chances = await self._chances(s)
            made = await self.deps.takes(s).open_repair(
                take_id,
                operator=step.operator,
                priced=await self.deps.generations(s).price(request.spec),
                recipe=request.recipe,
                cache_key=request.cache_key,
                defect_ids=[d.id for d in step.defects],
                instruction=request.words,
                chance=chances[step.operator],
                created_by=by,
            )
            return made.id

    async def _cut(self, take_id: UUID, step: Step) -> UUID:
        """The good beginning of the clip, as a file the model can carry on from."""
        media = self.deps.media
        if media is None or step.cut_s is None:
            raise InvalidInput("the clip cannot be cut")
        async with self.deps.db.session() as s:
            takes = self.deps.takes(s)
            clip = await takes.clip(await takes.get(take_id))
        assert clip is not None
        with tempfile.TemporaryDirectory(prefix="cut-") as tmp:
            source, dst = Path(tmp) / "clip.mp4", Path(tmp) / "beginning.mp4"
            await self.deps.store.download(clip.storage_key, source)
            until = min(step.cut_s, await seconds_of(media, source))
            await Renderer(media, self.post).assemble([(source, 0.0, until)], dst)
            data = await asyncio.to_thread(dst.read_bytes)
        async with self.deps.db.session() as s:
            stored = await self.deps.assets(s).put(
                data, mime="video/mp4", meta={"beginning_of": str(clip.id)}
            )
            return stored.asset.id

    # ------------------------------------------------------------------ the Autopilot
    async def decide(self, take_id: UUID) -> str:
        """What the Autopilot does of a clip that failed its checks: the best repair, inside the
        budget and the limits of the studio; else a person looks at it."""
        why, best = "", None
        async with self.deps.db.session() as s:
            takes = self.deps.takes(s)
            take = await takes.get(take_id)
            if take.status != "failed_qc":
                return take.status
            tried = len((await takes.of_units([take.unit_id]))[take.unit_id])
            if take.repair_depth >= self.limits.max_repair_depth:
                why = "depth"
            elif tried >= self.limits.max_per_unit:
                why = "takes"
            else:
                found = await self.options(s, take_id)
                best = next((o for o in found if o.recommended), None)
                why = "" if best else "no way"
            if best is not None:
                unit = await self.deps.compiler(s).unit(take.unit_id)
                assert self.deps.ui is not None
                estimate = await self.deps.guard.estimate_usd(
                    best.usd,
                    confirm_above_usd=self.deps.ui.confirm_above_usd,
                    scope="episode",
                    episode_id=unit.episode_id,
                )
                why = "budget" if estimate.blocking else ""
        if best is not None and not why:
            try:
                await self.launch(take_id, best.step, by=CONDUCTOR)
                return "repairing"
            except StudioError as exc:
                why = str(exc.detail)
        log.info("take.escalated", take_id=str(take_id), why=why)
        async with self.deps.db.session() as s:
            return await self.deps.takes(s).escalate(take_id)

    def blocking(self, code: str, severity: str, confidence: float) -> bool:
        return blocks(code, severity, confidence, self.qc.verdict)


async def windows_of(s: AsyncSession, take: models.Take, ir: GenerationUnitIR) -> list[ShotWindow]:
    """When each shot is on screen: as the check read it, else as it was asked."""
    c, sh = models.QcCheck, models.Shot
    rows = await s.execute(
        select(sh.key, c.t_start_ms, c.t_end_ms, c.passed)
        .join(sh, sh.id == c.shot_id)
        .where(c.take_id == take.id, c.check_type == "shot")
        .order_by(c.t_start_ms)
    )
    found = [ShotWindow(k, (a or 0) / 1000, (b or 0) / 1000, bool(p)) for k, a, b, p in rows]
    if found:
        return found
    at = 0.0
    for shot in ir.shots:
        found.append(ShotWindow(shot.shot_id, at, at + shot.duration_s, False))
        at += shot.duration_s
    return found


def _wrong(defects: Sequence[Found]) -> str:
    """What the next version must show, in the words of the check."""
    return edit_words(defects).removesuffix(" Change nothing else.")


def _when(defects: Sequence[Found]) -> tuple[float, float]:
    return min(d.start_s for d in defects), max(d.end_s for d in defects)


def _region(defects: Sequence[Found], seconds: float) -> Region | None:
    """The zone and the moment of the change, when they are known."""
    boxes: list[Any] = [box for d in defects if (box := d.evidence.get("box"))]
    box = tuple(boxes[0]) if len(defects) == 1 and boxes else None
    whole = any(d.evidence.get("whole") for d in defects)
    start, end = _when(defects)
    start, end = round(max(start, 0), 1), round(min(end, seconds), 1)
    if whole or end - start < 0.2 or (start <= 0.1 and end >= seconds - 0.1):
        return Region(box=box) if box else None
    return Region(box=box, t_start_ms=round(start * 1000), t_end_ms=round(end * 1000))


__all__ = ["RepairOption", "Repairs", "key_of", "windows_of"]
