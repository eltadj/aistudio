"""What each video model is worth, on the same few shots (docs/plan.md 15; ADR 0020; M9-07).

A trial clip is asked for exactly as an episode asks for its clips (`emit`, in the dialect of the
model) and judged with the questions of production. So a model added to config/capabilities.yaml
is tried as it is, with no code.

It is paid, so nothing starts by itself: a person launches a round from « Qualité », its price
first, or lets the night try what was never tried, up to an amount they set. The clips live in a
universe of their own, which no list shows. `model_evals` holds the marks the router reads.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.production import ClipBrief
from studio_core.compiler.dialects import UnitWords
from studio_core.compiler.emit import emit, tagged
from studio_core.config import RouterConfig
from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput, StudioError
from studio_core.ir.base import EntityRef
from studio_core.ir.generation import GenerationUnitIR, ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, SpecReference
from studio_core.ir.shot import Framing, PredicateKind
from studio_core.lab.explorations import ExplorationService
from studio_core.learning.outcomes import FirstPass, Outcomes, shot_class
from studio_core.learning.router import CANARY, FIRST_PASS, METRICS, Router, marks_of
from studio_core.logging import get_logger
from studio_core.perception.cuts import ShotWindow, sample_times
from studio_core.perception.judge import Answer, Question
from studio_core.perception.judge_set import (
    Case,
    JudgeSet,
    Picture,
    case,
    entity_id,
    load_judge_set,
)
from studio_core.perception.verdict import blocks
from studio_core.providers.base import ModelCapabilities
from studio_core.providers.llm import LLMImage

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("learning.canaries")
FILE = Path("evals") / "canaries.yaml"
UNIVERSE = "studio-model-trials"  # the slug of the universe no list shows
NIGHT = "model_trials_night"  # `studio_settings`: {"usd": 3.0}, or no line
PLANNER = "canary"
LOST_AFTER = timedelta(days=1)  # no workflow films and judges a clip for that long
PEOPLE = ("character", "creature")
_ROLES = {"location": RefRole.LOCATION_PLATE, "prop": RefRole.PROP}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Canary(_Strict):
    label: str = Field(min_length=1)  # shown in the interface (French)
    framing: Framing
    shows: list[str]
    says: str = Field(min_length=1)
    asks: list[tuple[str, PredicateKind, str]] = []


class CanarySet(_Strict):
    version: int = Field(ge=1)
    seconds: int = Field(ge=4, le=30)
    clips: dict[str, Canary] = Field(min_length=1)


@dataclass(frozen=True)
class Canaries:
    """The trial shots, on the drawn cast of the judge's own test."""

    set: CanarySet
    cast: JudgeSet
    pictures: Path

    def seconds(self, model: ModelCapabilities) -> int:
        """How long its trials are: those of the set, unless its shortest clip is longer."""
        return max(self.set.seconds, model.duration_s.min if model.duration_s else 0)

    def case(self, name: str, *, at_most: int, seconds: int | None = None) -> Case:
        one = self.set.clips[name]
        picture = Picture(
            image=name, framing=one.framing, shows=one.shows, says=one.says, asks=one.asks
        )
        length = seconds or self.set.seconds
        return case(self.cast, picture, at_most=at_most, seconds=length)

    def request(
        self, name: str, model: ModelCapabilities, stored: Mapping[str, tuple[UUID, str]]
    ) -> GenerationSpec:
        """What the model is asked for, written like a clip of an episode. `stored`: the asset and
        the hash of each picture."""
        seconds = self.seconds(model)
        one, cast = self.case(name, at_most=1, seconds=seconds), self.cast
        unit = GenerationUnitIR(
            unit_id="trial",
            shot_ids=[one.shot.shot_id],
            duration_s=seconds,
            aspect="9:16",
            shots=[one.shot],
        )
        references = [
            SpecReference(
                item=ReferenceItem(
                    asset_id=stored[picture][0],
                    sha256=stored[picture][1],
                    media="image",
                    role=_ROLES.get(cast.known[slug].kind, RefRole.IDENTITY),
                    entity=EntityRef(entity_id=entity_id(slug), slug=slug),
                    label=f"{cast.known[slug].name}, anchor",
                    reason="référence d’essai",
                ),
                source="auto",
                scope="temporary",
            )
            for slug, picture in one.shown
        ]
        words = UnitWords(
            names={entity_id(slug): who.name for slug, who in cast.known.items()},
            things={slug: who.name for slug, who in cast.known.items()},
            style=cast.style,
        )
        return emit(unit, references, model, planner_version=PLANNER, words=words)

    def shot_class(self, name: str) -> str:
        people = {entity_id(s) for s, one in self.cast.known.items() if one.kind in PEOPLE}
        return shot_class(self.case(name, at_most=1).shot, people)


def load_canaries(config_dir: Path) -> Canaries:
    path = config_dir / FILE
    try:
        found = CanarySet.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, ValidationError) as exc:
        raise ConfigError(f"invalid {path}: {exc}") from exc
    cast = load_judge_set(config_dir)
    named = {who for one in found.clips.values() for who in one.shows}
    named |= {who for one in found.clips.values() for who, _, _ in one.asks}
    if missing := named - set(cast.known):
        raise ConfigError(f"invalid {path}: unknown {', '.join(sorted(missing))}")
    return Canaries(found, cast, config_dir / "evals" / "judge")


@dataclass(frozen=True)
class Due:
    """A shot a model has to film."""

    model: ModelCapabilities
    canary: str
    usd: Decimal  # its film and its judgement


@dataclass(frozen=True)
class Opened:
    trial_id: UUID
    generation_id: UUID


@dataclass(frozen=True)
class FilmReport:
    """A video model, and what is known of it."""

    model: ModelCapabilities
    first: bool  # the one that films when nothing is known
    known: float  # how many clips speak for it
    trials: Sequence[bool]
    clips: Sequence[bool]  # of episodes, kept the first time or not
    dear: bool  # too dear to be chosen by itself
    round_usd: Decimal


@dataclass(frozen=True)
class ShotReport:
    """A kind of shot: who films it, and the last clip of each model."""

    label: str
    says: str
    shot_class: str
    chosen: ModelCapabilities
    last: Sequence[models.ModelTrial]


@dataclass(frozen=True)
class TrialsReport:
    films: Sequence[FilmReport]
    shots: Sequence[ShotReport]
    running: int
    night_usd: Decimal | None


class ModelTrials:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps
        if deps.learning is None or deps.canaries is None or deps.qc is None:
            raise ConfigError("the model trials were not given their configuration")
        self.config: RouterConfig = deps.learning.router
        self.canaries = deps.canaries
        self.qc = deps.qc

    # ------------------------------------------------------------------ what to film
    @property
    def ready(self) -> bool:
        """Claude looks at the clips: without it a trial would say nothing."""
        return self.deps.llm is not None and self.deps.media is not None

    def films(self) -> list[ModelCapabilities]:
        """Those that can film an episode, in the order of the configuration."""
        return [m for m in self.deps.backends.usable("video") if m.prompt_dialect is not None]

    def price(self, model: ModelCapabilities) -> Decimal:
        """One trial clip and its judgement, at most: its dearest shot, as it is asked."""
        backend = self.deps.backends.get(model.backend_id)
        film = Decimal(0)
        for name in self.canaries.set.clips:
            shown = sorted({p for _, p in self.canaries.case(name, at_most=1).shown})
            spec = self.canaries.request(
                name, model, {p: (UUID(int=n), f"{n:064x}") for n, p in enumerate(shown, 1)}
            )
            asked = backend.build(spec, tagged(spec.references))
            film = max(film, Decimal(str(asked.estimated_cost_usd)))
        samples = self.qc.samples
        judging = (
            self.deps.scripts().agents().price_of_judging(samples.judge_images + samples.references)
        )
        return film + judging

    def round(self, backend_ids: Collection[str]) -> list[Due]:
        """Every shot, for the models a person picked."""
        known = {m.backend_id: m for m in self.films()}
        if missing := [b for b in backend_ids if b not in known]:
            raise InvalidInput(f"unknown model {', '.join(missing)}", field="models")
        prices = {b: self.price(known[b]) for b in set(backend_ids)}
        return [
            Due(m, name, prices[b])
            for name in self.canaries.set.clips
            for b, m in known.items()
            if b in prices
        ]

    async def due(self, session: AsyncSession, now: datetime) -> list[Due]:
        """What the night may film: what was never tried first, then what was tried long ago. A
        shot that could not be filmed waits for the next night; a model too dear to be chosen
        waits for a person."""
        films, router = self.films(), Router(self.config, ())
        t = models.ModelTrial
        rows = await session.scalars(
            select(t)
            .where(t.version == self.canaries.set.version)
            .ext(distinct_on(t.backend_id, t.model, t.canary))
            .order_by(t.backend_id, t.model, t.canary, t.created_at.desc())
        )
        last = {(r.backend_id, r.model, r.canary): r for r in rows}
        found: list[tuple[datetime, Due]] = []
        for due in self.round([m.backend_id for m in films if not router.too_dear(m, films[0])]):
            row = last.get((due.model.backend_id, _model(due.model), due.canary))
            wait = timedelta(days=self.config.every_days)
            if row is not None and row.status == "failed":
                wait = timedelta(0)
            if row is None or row.created_at + wait <= now:
                found.append(
                    (datetime.min.replace(tzinfo=UTC) if row is None else row.created_at, due)
                )
        return [due for _, due in sorted(found, key=lambda f: f[0])]

    # ------------------------------------------------------------------ the night's budget
    async def night_usd(self, session: AsyncSession) -> Decimal | None:
        """What a person lets the night spend; None: nothing starts by itself."""
        row = await session.get(models.StudioSetting, NIGHT)
        return None if row is None else Decimal(str(row.value["usd"]))

    async def set_night(self, session: AsyncSession, usd: Decimal | None, *, by: str) -> None:
        s = models.StudioSetting
        if usd is None:
            await session.execute(delete(s).where(s.key == NIGHT))
            return
        row = {"value": {"usd": float(usd)}, "updated_by": by, "updated_at": datetime.now(UTC)}
        await session.execute(
            insert(s)
            .values(key=NIGHT, **row)
            .on_conflict_do_update(index_elements=[s.key], set_=row)
        )

    async def night(self, now: datetime | None = None) -> list[Opened]:
        """The trials of this night, within what a person allowed."""
        if not self.ready:
            return []
        async with self.deps.db.session() as s:
            left = await self.night_usd(s)
            if left is None:
                return []
            chosen = []
            for due in await self.due(s, now or datetime.now(UTC)):
                if due.usd > left:
                    continue
                left -= due.usd
                chosen.append(due)
            opened = await self.open(s, chosen, by="agent:night")
        log.info("models.night", clips=len(opened))
        return opened

    # ------------------------------------------------------------------ the clips
    async def open(self, session: AsyncSession, dues: Sequence[Due], *, by: str) -> list[Opened]:
        """The rows of these clips; the workflow films and judges them."""
        if not dues:
            return []
        exploration = await self._exploration(session)
        generations = self.deps.generations(session)
        opened = []
        for due in dues:
            priced = await generations.price(await self._spec(session, due))
            generation = await generations.create(exploration, priced, created_by=by)
            trial = models.ModelTrial(
                backend_id=due.model.backend_id,
                model=_model(due.model),
                canary=due.canary,
                version=self.canaries.set.version,
                shot_class=self.canaries.shot_class(due.canary),
                generation_id=generation.id,
                status="filming",
                created_by=by,
            )
            session.add(trial)
            await session.flush()
            opened.append(Opened(trial.id, generation.id))
        return opened

    async def _exploration(self, session: AsyncSession) -> models.Exploration:
        u, e = models.Universe, models.Exploration
        await session.execute(
            insert(u)
            .values(slug=UNIVERSE, name="Essais des modèles")
            .on_conflict_do_nothing(index_elements=[u.slug])
        )
        universe = await session.scalar(
            select(u).where(u.slug == UNIVERSE).with_for_update(key_share=True)
        )
        assert universe is not None
        found: models.Exploration | None = await session.scalar(
            select(e).where(e.universe_id == universe.id).limit(1)
        )
        if found is not None:
            return found
        assert self.deps.ui is not None
        return await ExplorationService(session, self.deps.ui).create(
            universe.id, "free", created_by="agent:studio", title="Essais des modèles"
        )

    async def _spec(self, session: AsyncSession, due: Due) -> GenerationSpec:
        assets = self.deps.assets(session)
        stored = {}
        for _, picture in self._case(due.canary).shown:
            data = await asyncio.to_thread((self.canaries.pictures / picture).read_bytes)
            asset = (await assets.put(data, mime="image/png")).asset
            stored[picture] = (asset.id, asset.sha256)
        return self.canaries.request(due.canary, due.model, stored)

    def _case(self, canary: str) -> Case:
        return self.canaries.case(canary, at_most=self.qc.judge.max_questions)

    # ------------------------------------------------------------------ the verdict
    async def judge(self, trial_id: UUID) -> str:
        """Look at a clip once it is there, and write what the models are worth. Returns the
        status of the trial."""
        async with self.deps.db.session() as s:
            trial = await s.get_one(models.ModelTrial, trial_id)
            if trial.status != "filming":
                return trial.status
            o, a = models.GenerationOutput, models.Asset
            clip = await s.scalar(
                select(a)
                .join(o, o.asset_id == a.id)
                .where(o.generation_id == trial.generation_id)
                .order_by(o.index)
                .limit(1)
            )
        if clip is None or trial.canary not in self.canaries.set.clips:
            return await self._write(trial_id, None, [])
        one = self._case(trial.canary)
        try:
            answers = await self._look(trial, clip, one)
        except StudioError as exc:  # the budget is spent, the answer has no sense…
            if exc.retryable:
                raise
            log.warning("models.not_judged", trial_id=str(trial_id), why=exc.detail)
            return await self._write(trial_id, None, [])
        return await self._write(trial_id, one.questions, answers)

    async def _look(self, trial: models.ModelTrial, clip: models.Asset, one: Case) -> list[Answer]:
        media, samples, cast = self.deps.media, self.qc.samples, self.canaries.cast
        assert media is not None
        length = (clip.duration_ms or self.canaries.set.seconds * 1000) / 1000
        window = ShotWindow(one.shot.shot_id, 0.0, length, True)
        with tempfile.TemporaryDirectory(prefix="trial-") as folder:
            tmp = Path(folder)
            path = tmp / "clip.mp4"
            await self.deps.store.download(clip.storage_key, path)
            frames = []
            times = sample_times([window], samples.judge_per_s, samples.judge_images)
            for n, (shot, at) in enumerate(times):
                image = await media.still(
                    path, tmp / f"{n:02d}.jpg", at_s=at, side_px=samples.judge_side_px
                )
                data = await asyncio.to_thread(image.read_bytes)
                frames.append((shot, at, LLMImage(media_type="image/jpeg", data=data)))
        references = [
            LLMImage(
                media_type="image/png",
                data=await asyncio.to_thread((self.canaries.pictures / picture).read_bytes),
                label=label,
            )
            for label, picture in one.references[: samples.references]
        ]
        agents = self.deps.scripts().agents()
        brief = ClipBrief(
            shots=[one.shot],
            names={entity_id(slug): who.name for slug, who in cast.known.items()},
            questions=one.questions,
            references=references,
            frames=frames,
        )
        about = {"trial": trial.canary, "backend_id": trial.backend_id}
        return (await agents.run(agents.judge(brief, about=about))).output.answers

    async def _write(
        self, trial_id: UUID, asked: Sequence[Question] | None, answers: Sequence[Answer]
    ) -> str:
        """`asked`: None when nobody could look at it."""
        of = {q.number: q for q in asked or ()}
        wrong = [
            a.seen.strip() or of[a.question].text
            for a in answers
            if a.verdict == "no"
            and blocks(of[a.question].code, of[a.question].severity, a.confidence, self.qc.verdict)
        ]
        async with self.deps.db.session() as s:
            trial = await s.get_one(models.ModelTrial, trial_id, with_for_update=True)
            if trial.status == "filming":
                trial.status = "failed" if asked is None else "judged"
                trial.is_right = None if asked is None else not wrong
                trial.answers, trial.wrong = len(answers), wrong
                trial.judged_at = datetime.now(UTC)
                await s.flush()
                await self.score(s)
            return trial.status

    # ------------------------------------------------------------------ the marks
    async def score(self, session: AsyncSession, now: datetime | None = None) -> None:
        """What each model is worth, by kind of shot: `model_evals`, which the router reads."""
        now = now or datetime.now(UTC)
        u, t = models.Universe, models.ModelTrial
        # One at a time: clips are judged together.
        await session.execute(
            select(u.id).where(u.slug == UNIVERSE).with_for_update(key_share=True)
        )
        await session.execute(  # nobody came back to it
            update(t)
            .where(t.status == "filming", t.created_at < now - LOST_AFTER)
            .values(status="failed", judged_at=now)
        )
        seen: Mapping[tuple[str, str, str], list[bool]] = defaultdict(list)
        for first in await self._clips(session, now):
            seen[first.backend_id, first.shot_class, FIRST_PASS].append(first.kept)
        for trial in await self.trials(session):
            if trial.is_right is not None:
                seen[trial.backend_id, trial.shot_class, CANARY].append(trial.is_right)
        e = models.ModelEval
        await session.execute(delete(e).where(e.metric.in_(METRICS)))
        session.add_all(
            models.ModelEval(
                backend_id=backend_id,
                shot_class=kind,
                metric=metric,
                value=sum(kept) / len(kept),
                n=len(kept),
            )
            for (backend_id, kind, metric), kept in seen.items()
        )
        await session.flush()

    async def _clips(self, session: AsyncSession, now: datetime) -> list[FirstPass]:
        """The clips of episodes a person decided on, by their first version."""
        return await Outcomes(session).first_passes(now - timedelta(days=self.config.days))

    async def report(self, session: AsyncSession, now: datetime | None = None) -> TrialsReport:
        films = self.films()
        router = Router(self.config, await marks_of(session))
        clips = await self._clips(session, now or datetime.now(UTC))
        trials = await self.trials(session)
        last = {(t.backend_id, t.canary): t for t in trials}  # the last one of each
        t = models.ModelTrial
        return TrialsReport(
            films=[
                FilmReport(
                    model=m,
                    first=n == 0,
                    known=router.known(m.backend_id),
                    trials=[
                        t.is_right
                        for t in trials
                        if t.backend_id == m.backend_id and t.is_right is not None
                    ],
                    clips=[c.kept for c in clips if c.backend_id == m.backend_id],
                    dear=router.too_dear(m, films[0]),
                    round_usd=self.price(m) * len(self.canaries.set.clips),
                )
                for n, m in enumerate(films)
            ],
            shots=[
                ShotReport(
                    label=one.label,
                    says=one.says,
                    shot_class=(kind := self.canaries.shot_class(name)),
                    chosen=router.choose(films, kind),
                    last=[last[m.backend_id, name] for m in films if (m.backend_id, name) in last],
                )
                for name, one in self.canaries.set.clips.items()
                if films
            ],
            running=await session.scalar(
                select(func.count()).select_from(t).where(t.status == "filming")
            )
            or 0,
            night_usd=await self.night_usd(session),
        )

    async def trials(self, session: AsyncSession) -> list[models.ModelTrial]:
        """The last clips of the models as they are now, the last one at the end: another model
        behind the same name, or other shots, start again from nothing."""
        t = models.ModelTrial
        now = {m.backend_id: _model(m) for m in self.films()}
        rows = await session.scalars(
            select(t)
            .where(t.version == self.canaries.set.version, t.backend_id.in_(now))
            .order_by(t.created_at.desc(), t.id)
        )
        kept: dict[tuple[str, str], list[models.ModelTrial]] = defaultdict(list)
        for row in rows:
            mine = kept[row.backend_id, row.canary]
            if row.model == now[row.backend_id] and len(mine) < self.config.rounds:
                mine.append(row)
        return sorted((r for rows in kept.values() for r in rows), key=lambda r: r.created_at)


def _model(model: ModelCapabilities) -> str:
    return model.model or model.backend_id


__all__ = [
    "UNIVERSE",
    "Canaries",
    "CanarySet",
    "Due",
    "ModelTrials",
    "Opened",
    "load_canaries",
]
