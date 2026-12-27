"""The Autopilot of the guided journeys (docs/plan.md 12, 17.7 and 17.10; L2-09, ADR 0012).

A run conducts one exploration inside an envelope: `LabAutopilotWorkflow` asks `decide` for the
next action, does it, and asks again. `decide` reads the state of the journey (profile,
concepts, chosen concept, sheet, references, voices), never a script of what should have
happened, so a person may act meanwhile and a stopped run goes on from where things are.

    profile    Claude writes the profile from the description, and it is applied
    concepts   one generation of concepts; Claude ranks them, keeps the best, chooses the first
    sheet      one generation per cell of the sets of config/ui.yaml
    —          always a stop: a person validates the references (hard rule 11)
    voices     voice proposals for a character

It stops, with a reason and what to do, on an envelope used at `stop_at`, a refused content, a
failed generation, an image the checks doubt, references to validate, and at the end: canon is
a person's decision. A stop is a notice, a card in Claude's panel and an item to handle.
Everything it writes is a draft or a candidate, as a person's own launch would be.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService, ImageEmbedder
from studio_core.assets.capsules import Actor
from studio_core.assets.embeddings import cosine
from studio_core.assets.vectors import AssetVectors
from studio_core.config import AutopilotConfig, CapsulesConfig, LabPresetsConfig, UiConfig
from studio_core.db import models
from studio_core.errors import (
    AlreadyExists,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
    ProviderUnavailable,
    StudioError,
)
from studio_core.ir.lab import EntityProfile, GenerationSpec
from studio_core.ir.prompt import PromptDoc
from studio_core.lab.assist import AssistService
from studio_core.lab.capsule_build import EMBEDDING_UNIT
from studio_core.lab.drafts import EntityDraftService
from studio_core.lab.explorations import (
    AUTOPILOT_STEPS,
    AutopilotStep,
    Brief,
    Envelope,
    ExplorationService,
)
from studio_core.lab.generations import GenerationService, Priced
from studio_core.lab.image_model import ImageModels
from studio_core.lab.journey import JourneyService
from studio_core.lab.model_choice import ModelChoice
from studio_core.lab.orchestration import (
    AutopilotDecision,
    AutopilotReport,
    GenerationFailure,
)
from studio_core.lab.planning import plan_prompt
from studio_core.lab.sheets import (
    CharacterSheetService,
    SheetCell,
    SheetSet,
    SheetSetRequest,
    expand_set,
    framing_params,
    sheet_sets,
)
from studio_core.logging import get_logger
from studio_core.providers.budget import BudgetGuard, CapUsage
from studio_core.realtime import StreamEvent, publish
from studio_core.text_search import slugify

log = get_logger("lab.autopilot")

AGENT = Actor(kind="agent", name="art-director")
VOICED = frozenset({"character", "creature"})
StepStatus = Literal["planned", "running", "done", "skipped"]
StopReason = Literal[
    "envelope",
    "actions",
    "content_policy",
    "failed",
    "cancelled",
    "concept",
    "doubt",
    "references",
    "canon",
]
DAILY_CAP = "Le plafond de dépense du jour est atteint : reprenez demain."
STEP_NAMES: dict[str, str] = {
    "profile": "la fiche",
    "concepts": "les concepts",
    "sheet": "la planche",
    "voices": "les voix",
}


@dataclass(frozen=True)
class PlannedStep:
    """A step of the envelope box: what it would make and about what it costs."""

    key: AutopilotStep
    needed: bool  # False: already done in this journey
    actions: int
    usd: Decimal


@dataclass(frozen=True)
class RunView:
    run: models.AutopilotRun
    title: str  # of its exploration
    usage: CapUsage
    step_usd: dict[str, Decimal]
    ready: bool  # stopped, and what it waited for is done


@dataclass(frozen=True)
class _State:
    """What the next decision reads, once."""

    exploration: models.Exploration
    entity: models.Entity
    profile: EntityProfile | None
    revision: int


def amended(spec: GenerationSpec, instruction: str, phrase: str) -> GenerationSpec:
    """`spec` with a person's instruction added to its words (`amend`, docs/plan.md 12)."""
    words = " ".join(instruction.split())
    if not words:
        return spec
    return spec.model_copy(
        update={"prompt": f"{spec.prompt} {phrase.format(instruction=words)}".strip()}
    )


async def amend_queued(
    generations: GenerationService,
    generation_ids: Sequence[UUID],
    instruction: str,
    *,
    phrase: str,
) -> int:
    """Give an instruction to generations not yet submitted; the others are left alone."""
    changed = 0
    words = " ".join(instruction.split())
    for generation_id in generation_ids:
        gen = await generations.get(generation_id, lock=True)
        # The words of a spoken line are what is said: an instruction would be read aloud.
        if gen.status != "queued" or gen.request is not None or gen.media == "audio":
            continue
        if gen.instruction == words:  # planned with it already
            continue
        priced = await generations.price(
            amended(GenerationSpec.model_validate(gen.spec), instruction, phrase)
        )
        gen.spec = priced.spec.model_dump(mode="json")
        gen.instruction = words
        gen.estimated_usd = priced.usd
        changed += 1
    await generations.session.flush()
    return changed


class AutopilotService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        generations: GenerationService,
        assets: AssetService,
        assist: AssistService,
        budget: BudgetGuard,
        presets: LabPresetsConfig,
        ui: UiConfig,
        capsules: CapsulesConfig | None = None,
        embedder: ImageEmbedder | None = None,
    ) -> None:
        self.session = session
        self.generations = generations
        self.assets = assets
        self.assist = assist
        self.budget = budget
        self.presets = presets
        self.ui = ui
        self.capsules = capsules
        self.embedder = embedder

    @property
    def config(self) -> AutopilotConfig:
        return self.ui.autopilot

    # ------------------------------------------------------------------ reading
    async def get(self, run_id: UUID, *, lock: bool = False) -> models.AutopilotRun:
        stmt = select(models.AutopilotRun).where(models.AutopilotRun.id == run_id)
        if lock:
            # The budget's own transaction writes ledger rows of this run meanwhile: their
            # foreign key would wait for a plain FOR UPDATE, and this one for them.
            stmt = stmt.with_for_update(key_share=True)
        found = await self.session.scalar(stmt)
        if found is None:
            raise NotFound(f"autopilot run {run_id} not found")
        return found

    async def latest(self, exploration_id: UUID) -> models.AutopilotRun | None:
        r = models.AutopilotRun
        found: models.AutopilotRun | None = await self.session.scalar(
            select(r)
            .where(r.exploration_id == exploration_id)
            .order_by(r.created_at.desc(), r.id)
            .limit(1)
        )
        return found

    async def listing(
        self, *, universe_id: UUID | None, statuses: Sequence[str]
    ) -> list[models.AutopilotRun]:
        r = models.AutopilotRun
        stmt = select(r).where(r.status.in_(statuses)).order_by(r.updated_at.desc(), r.id)
        if universe_id is not None:
            stmt = stmt.where(r.universe_id == universe_id)
        return list(await self.session.scalars(stmt))

    async def view(self, run: models.AutopilotRun) -> RunView:
        exploration = await self.session.get(models.Exploration, run.exploration_id)
        assert exploration is not None  # foreign key
        ids = [UUID(g) for step in run.steps for g in step["generation_ids"]]
        g = models.Generation
        costs: dict[str, Decimal] = {}
        if ids:
            rows = await self.session.execute(select(g.id, g.cost_usd).where(g.id.in_(ids)))
            costs = {str(i): usd for i, usd in rows.all()}
        step_usd = {
            step["key"]: Decimal(str(step["thought_usd"]))
            + sum((costs.get(i, Decimal(0)) for i in step["generation_ids"]), Decimal(0))
            for step in run.steps
        }
        usage = await self.budget.envelope(run.id)
        waiting = self._waiting(run, usage) or await self._undecided(run, exploration)
        return RunView(
            run,
            exploration.title,
            usage,
            step_usd,
            ready=run.status == "stopped" and waiting is None,
        )

    def _waiting(self, run: models.AutopilotRun, usage: CapUsage) -> InvalidInput | None:
        """The limit of the envelope a person must raise before the run goes on."""
        envelope = Envelope.model_validate(run.envelope)
        used = usage.spent_usd + usage.reserved_usd
        if used >= envelope.budget_usd * Decimal(str(self.config.stop_at)):
            return InvalidInput(
                f"{used} $ are used: give the run a larger budget", field="budget_usd"
            )
        if self._actions(run) >= envelope.max_steps:
            return InvalidInput(
                f"{self._actions(run)} actions are done: allow more", field="max_steps"
            )
        return None

    async def _undecided(
        self, run: models.AutopilotRun, exploration: models.Exploration
    ) -> InvalidStateTransition | None:
        """The decision a stopped run still waits for."""
        reason = (run.stop or {}).get("reason")
        if exploration.entity_id is None:
            return None
        if reason == "concept":
            entity = await self.session.get(models.Entity, exploration.entity_id)
            if entity is not None and entity.thumbnail_asset_id is None:
                return InvalidStateTransition("choose the concept first", reason=reason)
        if reason == "references" and await self._approved_images(exploration.entity_id) == 0:
            return InvalidStateTransition("approve a reference first", reason=reason)
        return None

    async def _state(self, exploration: models.Exploration) -> _State:
        if exploration.entity_id is None or not sheet_sets(self.presets, exploration.kind):
            raise InvalidInput("the Autopilot conducts guided journeys only", field="mode")
        if exploration.status != "active":
            raise InvalidStateTransition(f"exploration {exploration.id} is archived")
        entity = await self.session.get(models.Entity, exploration.entity_id)
        assert entity is not None  # foreign key
        ep = models.EntityProfile
        row = await self.session.scalar(
            select(ep).where(ep.entity_id == entity.id).order_by(ep.revision.desc()).limit(1)
        )
        return _State(
            exploration=exploration,
            entity=entity,
            profile=None if row is None else EntityProfile.model_validate(row.profile),
            revision=0 if row is None else row.revision,
        )

    @staticmethod
    def _profiled(state: _State) -> bool:
        return state.profile is not None and bool(state.profile.generation_prompt.segments)

    async def _concepts(self, state: _State) -> list[models.GenerationOutput]:
        """The images among which the concept is chosen, newest generation first."""
        o, g, a = models.GenerationOutput, models.Generation, models.Asset
        rows = await self.session.scalars(
            select(o)
            .join(g, g.id == o.generation_id)
            .join(a, a.id == o.asset_id)
            .where(
                g.exploration_id == state.exploration.id,
                g.sheet["set"].astext.is_(None),  # not a sheet: null in SQL, or in JSON
                a.kind == "image",
                o.state != "rejected",
            )
            .order_by(g.created_at.desc(), g.id, o.index)
            .limit(self.assist.config.assist.max_images)
        )
        return list(rows)

    def _sets(self, kind: str) -> list[SheetSet]:
        return [
            expand_set(self.presets, kind, SheetSetRequest(set=key))
            for key in self.config.sheets.get(kind, ())
            if key in sheet_sets(self.presets, kind)
        ]

    async def _sheet_images(self, state: _State) -> dict[tuple[str, str], models.GenerationOutput]:
        """The latest image of each cell made from the chosen concept."""
        o, g = models.GenerationOutput, models.Generation
        rows = await self.session.execute(
            select(o, g.sheet)
            .join(g, g.id == o.generation_id)
            .where(
                g.exploration_id == state.exploration.id,
                g.sheet["concept_asset_id"].astext == str(state.entity.thumbnail_asset_id),
                o.state != "rejected",
            )
            .order_by(g.created_at, o.index)
        )
        found: dict[tuple[str, str], models.GenerationOutput] = {}
        for output, sheet in rows.all():
            cells = (sheet or {}).get("cells") or []
            if sheet and len(cells) == 1:
                found[(sheet["set"], cells[0]["key"])] = output
        return found

    async def _missing_cells(self, state: _State) -> list[tuple[SheetSet, SheetCell]]:
        made = await self._sheet_images(state)
        return [
            (sheet_set, cell)
            for sheet_set in self._sets(state.exploration.kind)
            for cell in sheet_set.cells
            if (sheet_set.key, cell.key) not in made
        ]

    async def _approved_images(self, entity_id: UUID) -> int:
        ci, a = models.CapsuleItem, models.Asset
        count = await self.session.scalar(
            select(func.count())
            .select_from(ci)
            .join(a, a.id == ci.asset_id)
            .where(ci.entity_id == entity_id, ci.status == "approved", a.kind == "image")
        )
        return int(count or 0)

    async def _has_voices(self, state: _State) -> bool:
        g, ci = models.Generation, models.CapsuleItem
        heard = await self.session.scalar(
            select(func.count())
            .select_from(g)
            .where(
                g.exploration_id == state.exploration.id,
                g.media == "audio",
                g.status.in_(("queued", "submitted", "running", "completed")),
            )
        )
        chosen = await self.session.scalar(
            select(func.count())
            .select_from(ci)
            .where(ci.entity_id == state.entity.id, ci.role == "voice", ci.status == "approved")
        )
        return bool(heard or chosen)

    # ------------------------------------------------------------------ specs
    async def _image_model(self) -> ModelChoice:
        """The one a person works with, read at every step: they may change it as it goes."""
        return await ImageModels(self.session, self.generations.backends).current()

    async def _concept_spec(
        self, state: _State, words: PromptDoc, *, count: int
    ) -> tuple[Priced, PromptDoc]:
        """The concepts, planned as the composer would plan them, framed like the sheet."""
        choice = await self._image_model()
        caps = choice.model
        planned = await plan_prompt(
            self.session,
            assets=self.assets,
            presets=self.presets,
            ui=self.ui,
            caps=caps,
            universe_id=state.exploration.universe_id,
            prompt_doc=words,
            exploration_id=state.exploration.id,
        )
        framed = next(
            (
                framing_params(p, caps.params)
                for p in sheet_sets(self.presets, state.exploration.kind).values()
                if p.media == "image"
            ),
            {},
        )
        priced = await self.generations.price(
            GenerationSpec(
                media="image",
                operator="generate",
                backend_id=caps.backend_id,
                prompt=planned.prompt,
                references=planned.references,
                params=choice.params(framed),
                n_outputs=min(count, caps.max_outputs),
                planner_version=planned.plan.planner_version,
            )
        )
        return priced, planned.prompt_doc

    async def _voice_spec(self, state: _State) -> Priced | None:
        """The voice proposals from the profile's brief; None when no model designs voices."""
        designers = [
            m for m in self.generations.backends.usable("voice") if "voice_design" in m.operators
        ]
        if not designers or state.profile is None:
            return None
        caps = designers[0]
        brief = state.profile.voice_brief or state.profile.personality or state.profile.logline
        if not brief.strip():
            return None
        line = self.config.voice_line.format(name=state.entity.name)
        return await self.generations.price(
            GenerationSpec(
                media="audio",
                operator="voice_design",
                backend_id=caps.backend_id,
                prompt=brief.strip(),
                params={"text": line},
                n_outputs=min(self.config.voices, caps.max_outputs),
            )
        )

    # ------------------------------------------------------------------ before the start
    async def estimate(self, exploration: models.Exploration) -> list[PlannedStep]:
        """What each step would make and about what it costs, for the envelope box. A step that
        depends on an earlier one is priced on the model's usual image."""
        state = await self._state(exploration)
        brief = Brief.model_validate(exploration.brief)
        described = bool(brief.prompt.plain_text().strip() or brief.asset_ids)
        words = (
            state.profile.generation_prompt
            if self._profiled(state) and state.profile
            else PromptDoc.of_text(brief.prompt.plain_text().strip() or state.entity.name)
        )
        one, _ = await self._concept_spec(state, words, count=1)
        steps = []
        profiled = self._profiled(state)
        steps.append(
            PlannedStep(
                "profile",
                not profiled,
                0 if profiled else 1,
                Decimal(0)
                if profiled or not described
                else self.assist.estimate(
                    await self.assist.prepare_structure_profile(
                        state.entity.id,
                        description=brief.prompt,
                        asset_ids=brief.asset_ids,
                        mode="autopilot",
                    )
                ).usd,
            )
        )
        chosen = state.entity.thumbnail_asset_id is not None
        shown = await self._concepts(state)
        making = 0 if chosen or shown else 1
        images = Decimal(0)
        if making:
            images = (await self._concept_spec(state, words, count=self.config.concepts))[0].usd
        ranking = Decimal(0) if chosen else self.assist.estimate_ranking(self.config.concepts)
        steps.append(
            PlannedStep("concepts", not chosen, 0 if chosen else making + 1, images + ranking)
        )
        cells = (
            await self._missing_cells(state)
            if chosen
            else [(s, c) for s in self._sets(exploration.kind) for c in s.cells]
        )
        steps.append(PlannedStep("sheet", bool(cells), len(cells), one.usd * len(cells)))
        if exploration.kind in VOICED:
            spoken = await self._has_voices(state)
            voice = None if spoken else await self._voice_spec(state)
            steps.append(
                PlannedStep(
                    "voices",
                    not spoken,
                    0 if spoken else 1,
                    Decimal(0) if voice is None else voice.usd,
                )
            )
        return steps

    # ------------------------------------------------------------------ a person's decisions
    async def start(
        self, exploration_id: UUID, envelope: Envelope, *, created_by: str
    ) -> models.AutopilotRun:
        """A new run of the journey; the workflow takes it on."""
        explorations = ExplorationService(self.session, self.ui)
        exploration = await explorations.get(exploration_id, lock=True)
        state = await self._state(exploration)
        if state.entity.lifecycle != "draft":
            raise InvalidStateTransition(
                f"{state.entity.name} is {state.entity.lifecycle}: its journey is over"
            )
        current = await self.latest(exploration.id)
        if current is not None and current.status in models.AUTOPILOT_OPEN:
            raise AlreadyExists(f"the Autopilot already conducts {exploration.title}")
        brief = Brief.model_validate(exploration.brief)
        if not self._profiled(state) and not (brief.prompt.plain_text().strip() or brief.asset_ids):
            raise InvalidInput("describe what to create first", field="brief")
        planned = {p.key: p for p in await self.estimate(exploration)}
        if self.assist.llm is None and any(
            planned[k].needed for k in ("profile", "concepts") if k in envelope.steps
        ):
            raise ProviderUnavailable("Claude is not configured (ANTHROPIC_API_KEY)")
        allowed = [k for k in AUTOPILOT_STEPS if k in envelope.steps and k in planned]
        if not allowed:
            raise InvalidInput("choose at least one step", field="envelope.steps")
        run = models.AutopilotRun(
            universe_id=exploration.universe_id,
            exploration_id=exploration.id,
            status="running",
            envelope=envelope.model_dump(mode="json"),
            steps=[
                {
                    "key": key,
                    "status": "planned" if planned[key].needed else "done",
                    "estimated_usd": str(planned[key].usd),
                    "thought_usd": "0",
                    "actions": 0,
                    "note": "",
                    "generation_ids": [],
                }
                for key in allowed
            ],
            created_by=created_by,
        )
        self.session.add(run)
        exploration.mode = "autopilot"
        exploration.envelope = envelope.model_dump(mode="json")
        await self.session.flush()
        await self.session.refresh(run)
        await self._publish(run)
        log.info(
            "autopilot.started",
            run_id=str(run.id),
            exploration_id=str(exploration.id),
            budget_usd=str(envelope.budget_usd),
        )
        return run

    async def resume(
        self,
        run_id: UUID,
        *,
        budget_usd: Decimal | None = None,
        max_steps: int | None = None,
        instruction: str | None = None,
    ) -> models.AutopilotRun:
        """Go on after a stop: with a larger envelope when it was used up, after the decision
        it waited for, or as it is (a doubt accepted, a failure tried again)."""
        run = await self.get(run_id, lock=True)
        if run.status != "stopped":
            raise InvalidStateTransition(f"this run is {run.status}, not stopped")
        envelope = Envelope.model_validate(run.envelope)
        envelope = envelope.model_copy(
            update={
                "budget_usd": budget_usd or envelope.budget_usd,
                "max_steps": max_steps or envelope.max_steps,
            }
        )
        run.envelope = envelope.model_dump(mode="json")
        exploration = await self.session.get(models.Exploration, run.exploration_id)
        assert exploration is not None  # foreign key
        if waiting := self._waiting(run, await self.budget.envelope(run.id)):
            raise waiting
        if undecided := await self._undecided(run, exploration):
            raise undecided
        if (run.stop or {}).get("reason") == "doubt" and "doubt" not in run.accepted:
            run.accepted = [*run.accepted, "doubt"]
        if instruction is not None:
            run.instruction = " ".join(instruction.split())
        run.status = "running"
        run.stop = None
        run.updated_at = func.now()
        await self.session.flush()
        await self.session.refresh(run)
        await self._publish(run)
        return run

    async def pause(self, run_id: UUID, paused: bool) -> models.AutopilotRun:
        """What the console shows at once; the workflow obeys its own signal."""
        run = await self.get(run_id, lock=True)
        if run.status not in ("running", "paused"):
            raise InvalidStateTransition(f"this run is {run.status}")
        run.status = "paused" if paused else "running"
        run.updated_at = func.now()
        await self.session.flush()
        await self.session.refresh(run)
        await self._publish(run)
        return run

    async def amend(self, run_id: UUID, instruction: str) -> models.AutopilotRun:
        """What the console shows at once; the images planned from now on read it."""
        run = await self.get(run_id, lock=True)
        if run.status not in ("running", "paused"):
            raise InvalidStateTransition(f"this run is {run.status}: continue it with a new one")
        run.instruction = " ".join(instruction.split())
        run.updated_at = func.now()
        await self.session.flush()
        await self.session.refresh(run)
        await self._publish(run)
        return run

    async def close(self, run_id: UUID) -> models.AutopilotRun:
        """« Reprendre la main »: the run ends; what it made stays."""
        run = await self.get(run_id, lock=True)
        if run.status in models.AUTOPILOT_OPEN:
            run.status = "cancelled"
            run.stop = None
            run.ended_at = func.now()
            run.updated_at = func.now()
            await self.session.flush()
            await self.session.refresh(run)
            await self._publish(run)
            log.info("autopilot.closed", run_id=str(run.id))
        return run

    # ------------------------------------------------------------------ the worker's side
    async def decide(self, run_id: UUID, report: AutopilotReport) -> AutopilotDecision:
        """The next action of a run, from what happened last and where the journey stands."""
        run = await self.get(run_id, lock=True)
        if run.status not in ("running", "paused"):
            return AutopilotDecision(do="end")
        if report.instruction.strip():
            run.instruction = " ".join(report.instruction.split())
        exploration = await self.session.get(models.Exploration, run.exploration_id)
        assert exploration is not None  # foreign key
        try:
            state = await self._state(exploration)
        except StudioError as exc:
            return await self._stop(run, "failed", "", detail=exc.detail)
        if report.failure is not None:
            return await self._failed(run, report.step, report.failure)
        if report.generation_id is not None:
            gen = await self.generations.get(UUID(report.generation_id))
            if gen.status != "completed":
                failure = GenerationFailure.of(gen.error, gen.status)
                if gen.status == "cancelled":
                    return await self._stop(run, "cancelled", report.step)
                return await self._failed(run, report.step, failure)
        for key in [s["key"] for s in run.steps if s["key"] != "voices"]:
            if (decision := await self._next(run, state, key)) is not None:
                return decision
            self._mark(run, key, "done")
        # Never automatic (docs/plan.md 17.7, step 10): the references are a person's decision.
        if await self._approved_images(state.entity.id) == 0:
            return await self._stop(run, "references", "sheet")
        if any(s["key"] == "voices" for s in run.steps):
            if (decision := await self._next(run, state, "voices")) is not None:
                return decision
            if self._step(run, "voices")["status"] == "planned":
                self._mark(run, "voices", "skipped")
            else:
                self._mark(run, "voices", "done")
        return await self._stop(run, "canon", "", status="completed")

    async def _next(
        self, run: models.AutopilotRun, state: _State, key: str
    ) -> AutopilotDecision | None:
        """What the step still needs; None when it is done."""
        if key == "profile":
            if self._profiled(state):
                return None
            return await self._gate(run, key, Decimal(0)) or self._think(run, key)
        if key == "concepts":
            if state.entity.thumbnail_asset_id is not None:
                return None
            if await self._concepts(state):
                if "concept" in run.envelope["stop_on"]:
                    return await self._stop(run, "concept", key)
                return await self._gate(run, key, Decimal(0)) or self._think(run, key)
            if state.profile is None or not self._profiled(state):
                return await self._stop(run, "failed", key, detail="La fiche n’a pas de prompt.")
            priced, doc = await self._concept_spec(
                state, state.profile.generation_prompt, count=self.config.concepts
            )
            return await self._launch(run, state, key, priced, prompt_doc=doc)
        if key == "sheet":
            if state.entity.thumbnail_asset_id is None:
                return await self._stop(run, "concept", "concepts")
            missing = await self._missing_cells(state)
            if missing:
                return await self._cell(run, state, *missing[0])
            if "doubt" in run.envelope["stop_on"] and "doubt" not in run.accepted:
                doubtful = await self._doubtful(run, state)
                if doubtful:
                    return await self._stop(run, "doubt", key, output_ids=doubtful)
            return None
        if key == "voices":
            if await self._has_voices(state):
                return None
            voice = await self._voice_spec(state)
            return None if voice is None else await self._launch(run, state, key, voice)
        raise InvalidInput(f"unknown step {key!r}")

    async def _cell(
        self, run: models.AutopilotRun, state: _State, sheet_set: SheetSet, cell: SheetCell
    ) -> AutopilotDecision:
        sheets = CharacterSheetService(self.session, self.generations, self.presets)
        context = await sheets.context(state.exploration)
        choice = await self._image_model()
        priced = await self.generations.price(
            sheets.spec(context, sheet_set, cell, choice.backend_id, choice.manner)
        )
        rank = len(self._step(run, "sheet")["generation_ids"])
        return await self._launch(
            run,
            state,
            "sheet",
            priced,
            sheet={
                "sheet_id": str(run.id),
                "concept_asset_id": str(context.concept.id),
                "set": sheet_set.key,
                "label": sheet_set.label,
                "cells": [cell.to_json()],
                "rank": rank,
            },
        )

    async def _launch(
        self,
        run: models.AutopilotRun,
        state: _State,
        key: str,
        priced: Priced,
        *,
        prompt_doc: PromptDoc | None = None,
        sheet: dict[str, Any] | None = None,
    ) -> AutopilotDecision:
        if run.instruction and priced.spec.media == "image":
            priced = await self.generations.price(
                amended(priced.spec, run.instruction, self.presets.amendment)
            )
        if (stop := await self._gate(run, key, priced.usd)) is not None:
            return stop
        generation = await self.generations.create(
            state.exploration,
            priced,
            created_by=AGENT.reviewer,
            prompt_doc=prompt_doc,
            sheet=sheet,
        )
        generation.autopilot_run_id = run.id
        generation.mode = "autopilot"
        if run.instruction and priced.spec.media == "image":
            generation.instruction = run.instruction
        step = self._step(run, key)
        self._mark(
            run,
            key,
            "running",
            actions=step["actions"] + 1,
            generation_ids=[*step["generation_ids"], str(generation.id)],
        )
        await ExplorationService(self.session, self.ui).touch(state.exploration)
        await self._publish(run)
        return AutopilotDecision(do="generate", step=key, generation_id=str(generation.id))

    def _think(self, run: models.AutopilotRun, key: str) -> AutopilotDecision:
        self._mark(run, key, "running")
        return AutopilotDecision(do="think", step=key)

    async def _gate(
        self, run: models.AutopilotRun, key: str, usd: Decimal
    ) -> AutopilotDecision | None:
        """A stop when the envelope is nearly used, or cannot hold the next action."""
        usage = await self.budget.envelope(run.id)
        used = usage.spent_usd + usage.reserved_usd
        if used >= usage.cap_usd * Decimal(str(self.config.stop_at)) or usd > usage.remaining_usd:
            return await self._stop(run, "envelope", key)
        if self._actions(run) >= int(run.envelope["max_steps"]):
            return await self._stop(run, "actions", key)
        return None

    async def _failed(
        self, run: models.AutopilotRun, key: str, failure: GenerationFailure
    ) -> AutopilotDecision:
        if failure.code == "budget_exceeded":
            if "envelope" in failure.message:
                return await self._stop(run, "envelope", key)
            return await self._stop(run, "failed", key, detail=DAILY_CAP)
        reason: StopReason = (
            "content_policy"
            if failure.code in ("content_policy", "content_policy_violation")
            else "failed"
        )
        said = failure.to_json()
        return await self._stop(run, reason, key, detail=str(said.get("title") or ""))

    async def _doubtful(self, run: models.AutopilotRun, state: _State) -> list[UUID]:
        """Sheet images the checks suspect: several figures, a copy of another cell, or, when
        an embedder is configured, a likeness to the concept below the threshold."""
        images = list((await self._sheet_images(state)).values())
        found = [
            o.id
            for o in images
            if (c := (o.scores or {}).get("composition"))
            and (c.get("suspect") or c.get("duplicate_of"))
        ]
        found += [i for i in await self._drifting(run, state, images) if i not in found]
        return found

    async def _drifting(
        self,
        run: models.AutopilotRun,
        state: _State,
        images: Sequence[models.GenerationOutput],
    ) -> list[UUID]:
        concept_id = state.entity.thumbnail_asset_id
        if self.embedder is None or self.capsules is None or concept_id is None or not images:
            return []
        vectors = AssetVectors(self.session, self.embedder.model)
        wanted = [concept_id, *(o.asset_id for o in images)]
        try:
            missing = await vectors.missing(wanted)
            if missing:
                rows = await self.session.scalars(
                    select(models.Asset).where(models.Asset.id.in_(missing))
                )
                price = Decimal(str(self.embedder.usd_per_image))
                async with self.budget.spend(
                    provider=self.embedder.model,
                    usd=price * len(missing),
                    units=len(missing),
                    unit=EMBEDDING_UNIT,
                    scope="lab",
                    autopilot_run_id=run.id,
                ) as spend:
                    done = await vectors.embed(self.embedder, self.assist.store, list(rows))
                    spend.record(price * done, units=done)
                step = self._step(run, "sheet")
                thought = Decimal(step["thought_usd"]) + price * done
                self._mark(run, "sheet", step["status"], thought_usd=str(thought))
            known = await vectors.known(wanted)
        except StudioError as exc:
            log.warning("autopilot.identity_unread", run_id=str(run.id), error=exc.detail)
            return []
        return [
            o.id
            for o in images
            if cosine(known[o.asset_id], known[concept_id]) < self.capsules.identity_threshold
        ]

    async def think(self, run_id: UUID, key: str) -> None:
        """A step Claude does: write the profile and apply it, or rank the concepts."""
        run = await self.get(run_id)
        exploration = await self.session.get(models.Exploration, run.exploration_id)
        assert exploration is not None  # foreign key
        state = await self._state(exploration)
        if key == "profile":
            if self._profiled(state):
                return  # an earlier attempt applied it
            spent, note = await self._write_profile(run, state)
        elif key == "concepts":
            if state.entity.thumbnail_asset_id is not None:
                return
            spent, note = await self._choose(run, state)
        else:
            raise InvalidInput(f"Claude has nothing to do in {key!r}")
        run = await self.get(run_id, lock=True)
        step = self._step(run, key)
        self._mark(
            run,
            key,
            "running",
            actions=step["actions"] + 1,
            thought_usd=str(Decimal(step["thought_usd"]) + spent),
            note=note,
        )
        await self.session.flush()
        await self._publish(run)

    async def _write_profile(self, run: models.AutopilotRun, state: _State) -> tuple[Decimal, str]:
        brief = Brief.model_validate(state.exploration.brief)
        answer = await self.assist.run(
            await self.assist.prepare_structure_profile(
                state.entity.id,
                description=brief.prompt,
                asset_ids=brief.asset_ids,
                mode="autopilot",
            ),
            autopilot_run_id=run.id,
        )
        profile = answer.output.profile
        drafts = EntityDraftService(self.session)
        await drafts.add_profile(state.entity.id, profile, source=f"agent:{AGENT.name}")
        try:
            async with self.session.begin_nested():
                await drafts.update(state.entity.id, name=profile.name, slug=slugify(profile.name))
        except AlreadyExists:  # another entity has this slug: it stays provisional
            await drafts.update(state.entity.id, name=profile.name)
        state.exploration.title = profile.name
        await self.session.flush()
        return answer.cost_usd, profile.logline

    async def _choose(self, run: models.AutopilotRun, state: _State) -> tuple[Decimal, str]:
        outputs = await self._concepts(state)
        if not outputs:
            raise InvalidStateTransition("there is no concept to choose from")
        spent, note, best = Decimal(0), "", outputs[0].id
        if len(outputs) > 1:
            answer = await self.assist.run(
                await self.assist.prepare_rank_concepts(state.entity.id, [o.id for o in outputs]),
                autopilot_run_id=run.id,
            )
            ranking = answer.output
            spent, note, best = answer.cost_usd, ranking[0].reason, ranking[0].output_id
            kept = {r.output_id for r in ranking[: self.config.keep]}
            for output in outputs:
                if output.id in kept:
                    output.state = "kept"
        await JourneyService(self.session).choose_concept(state.exploration, best, actor=AGENT)
        return spent, note

    async def finish(self, run_id: UUID) -> None:
        """The workflow was cancelled, or a person took over."""
        await self.close(run_id)

    # ------------------------------------------------------------------ the run's record
    @staticmethod
    def _actions(run: models.AutopilotRun) -> int:
        return sum(int(s["actions"]) for s in run.steps)

    @staticmethod
    def _step(run: models.AutopilotRun, key: str) -> dict[str, Any]:
        return next(s for s in run.steps if s["key"] == key)

    def _mark(self, run: models.AutopilotRun, key: str, status: StepStatus, **changes: Any) -> None:
        run.steps = [
            {**s, "status": status, **changes} if s["key"] == key else s for s in run.steps
        ]
        run.updated_at = func.now()

    async def _stop(
        self,
        run: models.AutopilotRun,
        reason: StopReason,
        step: str,
        *,
        detail: str = "",
        output_ids: Sequence[UUID] = (),
        status: Literal["stopped", "completed"] = "stopped",
    ) -> AutopilotDecision:
        title, said = stop_words(reason, step, detail=detail, images=len(output_ids))
        run.status = status
        run.stop = {
            "reason": reason,
            "step": step,
            "title": title,
            "detail": said,
            "output_ids": [str(i) for i in output_ids],
            "at": datetime.now(UTC).isoformat(),
        }
        run.updated_at = func.now()
        if status == "completed":
            run.ended_at = func.now()
        self.session.add(
            models.ChatMessage(
                universe_id=run.universe_id,
                exploration_id=run.exploration_id,
                workspace="lab",
                role="assistant",
                content={
                    "text": f"{title} {said}".strip(),
                    "cards": [
                        {"kind": "autopilot", "run_id": str(run.id), "reason": reason, "step": step}
                    ],
                    "model": "",
                    "attempts": 0,
                    "cost_usd": 0,
                    "trace_id": "",
                },
            )
        )
        await self.session.flush()
        exploration = await self.session.get(models.Exploration, run.exploration_id)
        await publish(
            self.session,
            StreamEvent(
                type="autopilot.stopped",
                universe_id=run.universe_id,
                data={
                    "run_id": str(run.id),
                    "exploration_id": str(run.exploration_id),
                    "reason": reason,
                    "name": exploration.title if exploration is not None else "",
                    "title": title,
                    "status": status,
                },
            ),
        )
        log.info("autopilot.stopped", run_id=str(run.id), reason=reason, step=step)
        return AutopilotDecision(do="end")

    async def _publish(self, run: models.AutopilotRun) -> None:
        await self.session.flush()
        await publish(
            self.session,
            StreamEvent(
                type="workflow.progress",
                universe_id=run.universe_id,
                data={
                    "autopilot_run_id": str(run.id),
                    "exploration_id": str(run.exploration_id),
                    "status": run.status,
                },
            ),
        )


def stop_words(
    reason: StopReason, step: str, *, detail: str = "", images: int = 0
) -> tuple[str, str]:
    """A stop as the creator reads it: what happened, then what to do."""
    where = STEP_NAMES.get(step, "cette étape")
    match reason:
        case "envelope":
            return (
                "L’enveloppe est presque utilisée.",
                f"Augmentez-la pour continuer {where}, ou reprenez la main.",
            )
        case "actions":
            return (
                "Le nombre d’actions prévu est atteint.",
                f"Autorisez-en d’autres pour continuer {where}, ou reprenez la main.",
            )
        case "content_policy":
            return (
                "Le modèle a refusé une image : son contenu ne passe pas ses règles.",
                "Changez la consigne, puis continuez.",
            )
        case "failed":
            return (
                f"Une action a échoué pendant {where}.",
                detail or "Continuez pour réessayer, ou reprenez la main.",
            )
        case "cancelled":
            return ("Vous avez annulé une génération.", "Continuez pour la refaire autrement.")
        case "concept":
            return ("Les concepts sont prêts.", "Choisissez le vôtre, puis continuez.")
        case "doubt":
            several = images > 1
            return (
                f"{images} image{'s' if several else ''} de la planche "
                f"{'semblent' if several else 'semble'} à revoir.",
                "Regardez-les : refaites ce qui ne va pas, ou continuez ainsi.",
            )
        case "references":
            return (
                "La planche est prête : à vous de valider les images.",
                "Validez celles qui sont justes, puis continuez.",
            )
        case "canon":
            return (
                "Tout ce qui peut se faire sans vous est fait.",
                "Vérifiez les références, choisissez la voix, puis faites entrer au canon.",
            )
