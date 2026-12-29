"""Request and response bodies of the production routes: episodes, shots, clips, takes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from services.api.schemas import (
    AssetOut,
    CapUsageOut,
    EstimateOut,
    GenerationErrorOut,
    PlannedReferenceOut,
    ReferenceLimitsOut,
    ReferenceProblemOut,
)
from studio_core.assets.capsules import CapsuleStatus
from studio_core.compiler.references import UnitReferencePlan
from studio_core.config import CaptionsConfig, MatchConfig
from studio_core.db import models
from studio_core.ir.continuity import ContinuityNote, ContinuitySheet
from studio_core.ir.edit import FilmEdit
from studio_core.ir.generation import Aspect
from studio_core.ir.lab import ReferenceOverride, Region
from studio_core.ir.prompt import PromptDoc
from studio_core.ir.qc import DefectCode
from studio_core.ir.shot import Severity, ShotIR
from studio_core.ir.story import DialogueLine, StoryIR
from studio_core.lab.explorations import Mode
from studio_core.lab.references import tags_by_asset
from studio_core.ledger.lint.base import LintFinding
from studio_core.production.adoption import Misfit
from studio_core.production.compile import CompiledUnit
from studio_core.production.continuity import Dressed, NoteSource
from studio_core.production.repair_plan import RepairOperator
from studio_core.production.repairs import RepairOption
from studio_core.production.situation import Situation, Wait
from studio_core.production.state import (
    BuildProblem,
    BuildState,
    Continuity,
    Contradiction,
    EpisodeStatus,
    Step,
    stops,
)
from studio_core.production.steps import Launchable, StepPlan
from studio_core.production.take_state import TakeStatus
from studio_core.providers.budget import Estimate


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReferenceOverridesIn(_In):
    overrides: list[ReferenceOverride] = Field(
        max_length=50, description="All the changes of the person, in order; empty takes them back"
    )


# ------------------------------------------------------------------ episodes
class EpisodeIn(_In):
    intent: str = Field(
        min_length=1, max_length=2000, description="What happens, in the creator's words"
    )
    title: str = Field(default="", max_length=200)
    number: int | None = Field(default=None, ge=1, description="Default: after the last one")
    target_seconds: int | None = Field(default=None, ge=15, le=90)
    mode: Mode | None = None
    budget_usd: Decimal | None = Field(default=None, gt=0, le=10_000, decimal_places=2)


class EpisodePatch(_In):
    """Omitted fields are kept."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    intent: str | None = Field(default=None, min_length=1, max_length=2000)
    mode: Mode | None = None
    budget_usd: Decimal | None = Field(default=None, gt=0, le=10_000, decimal_places=2)
    paused: bool | None = Field(
        default=None, description="Paused, what was asked for finishes and nothing else starts"
    )


class EpisodeBudgetOut(BaseModel):
    cap_usd: float
    spent_usd: float
    reserved_usd: float
    remaining_usd: float

    @classmethod
    def of(cls, e: models.Episode) -> EpisodeBudgetOut:
        return cls(
            cap_usd=float(e.budget_usd),
            spent_usd=float(e.spent_usd),
            reserved_usd=float(e.reserved_usd),
            remaining_usd=float(e.budget_usd - e.spent_usd - e.reserved_usd),
        )


class EpisodeCardOut(BaseModel):
    """An episode in a list."""

    id: UUID
    universe_id: UUID
    number: int
    title: str
    intent: str
    status: EpisodeStatus
    mode: Mode
    paused: bool
    problem: BuildProblem | None = Field(description="What stopped it, in the creator's words")
    waits: Wait | None = Field(description="The decision it waits for, from its stage alone")
    budget: EpisodeBudgetOut
    thumbnail_asset_id: UUID | None = Field(description="The key image of its first shot")
    active_at: datetime = Field(description="When something was last asked for it")
    created_at: datetime
    published_at: datetime | None

    @classmethod
    def of(
        cls,
        e: models.Episode,
        universe_id: UUID,
        waits: Wait | None,
        thumbnail_asset_id: UUID | None,
        active_at: datetime,
    ) -> EpisodeCardOut:
        state = BuildState.read(e)
        return cls(
            id=e.id,
            universe_id=universe_id,
            number=e.number,
            title=e.title,
            intent=e.intent,
            status=e.status,
            mode=e.mode,
            paused=state.paused,
            problem=state.problem,
            waits=waits,
            budget=EpisodeBudgetOut.of(e),
            thumbnail_asset_id=thumbnail_asset_id,
            active_at=active_at,
            created_at=e.created_at,
            published_at=e.published_at,
        )


class EpisodesOut(BaseModel):
    episodes: list[EpisodeCardOut] = Field(description="The last one first")
    next_number: int
    target_seconds: int = Field(description="The usual length of an episode here")
    aspect: Aspect
    missing: list[Literal["character", "location"]] = Field(
        description="What the canon lacks for an episode to be written"
    )


class EpisodeOut(EpisodeCardOut):
    """The whole episode, and where it is."""

    workflow_id: str
    target_seconds: int
    aspect: Aspect
    doing: Step | None = Field(description="What the studio is doing now")
    done: int = Field(description="Of `total`: images and lines, or clips")
    total: int
    story: StoryIR | None
    reply: str = Field(description="What the showrunner said of its script")
    conflict: Contradiction | None = Field(
        description="Why it wrote none: what was asked contradicts the canon, and two ways out"
    )
    change_set_id: UUID | None = Field(
        description="What the script under review changes in the canon"
    )
    findings: list[LintFinding] = Field(description="What the rules of the canon say of it")
    drawn: bool = Field(description="Its shots are those of its script")
    behind: int = Field(description="Facts the canon received since the episode last read it")

    @classmethod
    def full(
        cls,
        card: EpisodeCardOut,
        e: models.Episode,
        now: Situation,
        *,
        target_seconds: int,
        aspect: Aspect,
        drawn: bool,
        behind: int,
    ) -> EpisodeOut:
        state = BuildState.read(e)
        return cls(
            **{**card.model_dump(), "waits": now.waits},
            workflow_id=e.workflow_id or "",
            target_seconds=target_seconds,
            aspect=aspect,
            doing=now.doing,
            done=now.done,
            total=now.total,
            story=StoryIR.model_validate(e.story_ir) if e.story_ir else None,
            reply=state.reply,
            conflict=state.conflict,
            change_set_id=state.change_set_id,
            findings=state.findings,
            drawn=drawn,
            behind=behind,
        )


class ScriptIn(_In):
    story: StoryIR


# ------------------------------------------------------------------ steps and gates
class StepIn(_In):
    note: str = Field(default="", max_length=2000, description="What the person asks of it")
    shots: list[UUID] = Field(
        default=[], max_length=60, description="Only these, again; empty: whatever is missing"
    )
    mend: bool = Field(
        default=False,
        description="Storyboard: also the images the check says are wrong, each with its remark",
    )


class StepLaunchIn(StepIn):
    confirm_usd: float | None = Field(
        default=None, ge=0, description="Required, ≥ the estimate, above confirm_above_usd"
    )


class GateIn(StepLaunchIn):
    decision: Literal["approve", "changes"]


class StepEstimateOut(BaseModel):
    step: Launchable
    images: int
    lines: int
    clips: int
    model: str = Field(description="The Claude model that writes; empty for images and clips")
    estimated_usd: float = Field(description="What the launch would reserve")
    max_usd: float = Field(description="If every attempt were needed")
    caps: list[CapUsageOut]
    blocking: Literal["episode", "lab", "daily"] | None
    requires_confirmation: bool
    confirm_above_usd: float
    check_usd: float = Field(
        description="Of the estimate: Claude comparing what is made, once it is there"
    )

    @classmethod
    def of(cls, plan: StepPlan, estimate: Estimate) -> StepEstimateOut:
        cap = estimate.blocking
        return cls(
            step=plan.step,
            images=plan.images,
            lines=plan.lines,
            clips=plan.clips,
            model=plan.model,
            estimated_usd=float(estimate.usd),
            max_usd=float(plan.max_usd),
            caps=[CapUsageOut.of(c) for c in estimate.caps],
            blocking=None if cap is None else cap.scope,
            requires_confirmation=estimate.requires_confirmation,
            confirm_above_usd=float(estimate.confirm_above_usd),
            check_usd=float(plan.check_usd),
        )


class EpisodeCostOut(BaseModel):
    """What the episode cost, and what is left to pay to finish it as it is."""

    spent_usd: float
    reserved_usd: float
    images: int
    lines: int
    storyboard_usd: float
    clips: int
    clips_usd: float
    total_usd: float = Field(description="Spent, reserved and left to pay")
    budget_usd: float


# ------------------------------------------------------------------ the storyboard
class ShotEntityOut(BaseModel):
    entity_id: UUID
    kind: str
    slug: str
    name: str
    thumbnail_asset_id: UUID | None


class ProductionJobOut(BaseModel):
    """The last thing asked for, when it is not there."""

    generation_id: UUID
    status: str
    error: GenerationErrorOut | None

    @classmethod
    def of(cls, g: models.Generation | None) -> ProductionJobOut | None:
        if g is None or g.status == "completed":
            return None
        return cls(
            generation_id=g.id,
            status=g.status,
            error=GenerationErrorOut.model_validate(g.error) if g.error else None,
        )


class ShotLineOut(BaseModel):
    line: DialogueLine
    speaker: str
    temporary: bool = Field(description="A ready voice: the character has none of their own")
    silent: bool = Field(description="No model of the studio can say it")
    audio: AssetOut | None
    job: ProductionJobOut | None


class StoryboardShotOut(BaseModel):
    id: UUID
    key: str
    ordinal: int
    version: int
    status: str
    shot: ShotIR
    entities: list[ShotEntityOut] = Field(description="Who and what it shows, the place last")
    image: AssetOut | None
    fresh: bool = Field(description="The image is the one of the shot as it is now")
    chosen: bool = Field(description="A person picked it")
    versions: list[AssetOut] = Field(description="The images made for it, the last one first")
    image_usd: float | None = Field(description="What drawing it again would cost")
    job: ProductionJobOut | None
    lines: list[ShotLineOut]
    references: list[PlannedReferenceOut]
    problems: list[ReferenceProblemOut]
    findings: list[LintFinding]
    unit_id: UUID | None = Field(description="The clip that films it")
    unit_key: str
    overrides: list[ReferenceOverride] = Field(
        description="What people changed in the references of that clip"
    )


class ShotLengthsOut(BaseModel):
    """How long a shot may last (config/production.yaml)."""

    min_s: float
    max_s: float
    step_s: float


class StoryboardOut(BaseModel):
    shots: list[StoryboardShotOut]
    animatic: AssetOut | None = Field(description="The last one made")
    animatic_current: bool = Field(description="It is the one of the storyboard as it is")
    findings: list[LintFinding] = Field(description="What the rules say of the whole list")
    lab_model: str = Field(description="The image model that draws")
    lengths: ShotLengthsOut


# ------------------------------------------------------------------ continuity
class ContinuityNoteOut(BaseModel):
    """Something that does not follow from one shot to the next."""

    note: ContinuityNote
    source: NoteSource = Field(description="Where it was seen: the sheet, the storyboard, the film")
    blocking: bool = Field(description="The episode waits for a person's answer to it")
    intended: bool = Field(description="A person said it is meant to be so")

    @classmethod
    def of(
        cls, note: ContinuityNote, source: NoteSource, continuity: Continuity
    ) -> ContinuityNoteOut:
        intended = note.note_id in continuity.intended
        return cls(
            note=note, source=source, blocking=stops(note) and not intended, intended=intended
        )


class OutfitChoiceOut(BaseModel):
    slug: str
    name: str


class DressedOut(BaseModel):
    """Somebody the sheet dresses, and the outfits an approved image shows them in."""

    entity_id: UUID
    slug: str
    name: str
    outfits: list[OutfitChoiceOut] = Field(description="Beyond their usual clothes")

    @classmethod
    def of(cls, person: Dressed) -> DressedOut:
        return cls(
            entity_id=person.entity.entity_id,
            slug=person.entity.slug,
            name=person.name,
            outfits=[OutfitChoiceOut(slug=s, name=n) for s, n in person.outfits.items()],
        )


class ContinuityOut(BaseModel):
    """What stays the same from one shot to the next (ADR 0023)."""

    wanted: bool = Field(description="Nothing is drawn before the sheet, unless a person says so")
    writing: bool
    sheet: ContinuitySheet | None
    people: list[DressedOut]
    notes: list[ContinuityNoteOut] = Field(
        description="What the sheet has to say, then what the images show, then the film"
    )
    waits: bool = Field(description="A person answers before anything is drawn")
    board: Literal["none", "due", "running", "done"] = Field(
        description="The images of the storyboard compared together: none before they are all "
        "there, or without a sheet; due when some are new since, or when it failed"
    )
    film: Literal["none", "due", "running", "done"] = Field(
        description="The finished film watched as a whole: none before it is assembled; due when "
        "a clip changed since, when it failed, or for an episode without a sheet nobody asked for"
    )
    viewer: str = Field(
        description="What somebody who knows nothing of the film understands, and asks"
    )


class NoteAnswerIn(_In):
    intended: bool = Field(description="« C’est voulu »: it no longer stops the episode")


class ShotImageIn(_In):
    asset_id: UUID | None = Field(description="Any image; null: back to the last one made")


# ------------------------------------------------------------------ clips and takes
class DefectEntityOut(BaseModel):
    id: UUID
    name: str


class DefectOut(BaseModel):
    """Something wrong in a clip, seen by the studio or by a person."""

    id: UUID
    code: DefectCode
    severity: Severity
    confidence: float = Field(description="How sure the studio is of it, 0 to 1")
    sure: bool = Field(description="Sure enough to say it is wrong")
    start_s: float
    end_s: float
    description: str
    shot: str | None = Field(description="The shot it is in (ep14.sh04)")
    entity: DefectEntityOut | None
    origin: Literal["perception", "human"]
    status: Literal["open", "repairing", "fixed", "accepted", "wontfix"]

    @classmethod
    def of(
        cls, d: models.Defect, shots: Mapping[UUID, str], names: Mapping[UUID, str], *, sure: bool
    ) -> DefectOut:
        who = UUID(str(i)) if (i := d.evidence.get("entity_id")) else None
        return cls(
            id=d.id,
            code=DefectCode(d.code),
            severity=d.severity,
            confidence=d.confidence,
            sure=sure,
            start_s=d.t_start_ms / 1000,
            end_s=d.t_end_ms / 1000,
            description=d.description,
            shot=shots.get(d.shot_id) if d.shot_id else None,
            entity=DefectEntityOut(id=who, name=names[who]) if who and who in names else None,
            origin=d.origin,
            status=d.status,
        )


class TakeRepairOut(BaseModel):
    """What this take repairs in the one before."""

    operator: RepairOperator
    defects: list[str] = Field(description="What was wrong")
    succeeded: bool | None = Field(description="Null: nobody could tell yet")


class RepairOptionOut(BaseModel):
    """A way to repair a take."""

    operator: RepairOperator
    shot: str | None = Field(description="The shot filmed again, for regenerate_shot")
    line: str | None = Field(description="The line said again, for redub")
    cut_s: float | None = Field(description="trim_continue: what is before is kept")
    defects: list[UUID] = Field(description="What it fixes")
    estimated_usd: float = Field(description="Its checks included")
    chance: float = Field(description="How often this way works, 0 to 1")
    recommended: bool

    @classmethod
    def of(cls, o: RepairOption) -> RepairOptionOut:
        return cls(
            operator=o.step.operator,
            shot=o.step.shot_id,
            line=o.step.line_id,
            cut_s=o.step.cut_s,
            defects=[d.id for d in o.step.defects],
            estimated_usd=float(o.usd),
            chance=o.chance,
            recommended=o.recommended,
        )


class RepairsOut(BaseModel):
    options: list[RepairOptionOut]
    confirm_above_usd: float


class NoteIn(_In):
    """What a person sees wrong: when, where on the image when it is there, and what it should
    be."""

    text: str = Field(min_length=1, max_length=2000)
    region: Region = Field(description="The moment (needed), and a zone of the image")
    about: Literal["image", "voice"] = "image"


class DefectPatch(_In):
    """`wontfix`: it is not a defect. `open`: it counts again."""

    status: Literal["open", "wontfix"]


class RepairIn(_In):
    """One of the options, and the person's own words when they have some."""

    operator: RepairOperator
    shot: str | None = None
    line: str | None = None
    defects: list[UUID] | None = Field(default=None, max_length=40)
    note: str = Field(default="", max_length=2000)
    confirm_usd: float | None = Field(default=None, ge=0)


class TakeOriginOut(BaseModel):
    """The exploration of the Lab a take was adopted from."""

    id: UUID
    title: str


class TakeOut(BaseModel):
    id: UUID
    unit_id: UUID
    generation_id: UUID
    parent_take_id: UUID | None
    operator: str
    status: TakeStatus
    current: bool = Field(description="It answers the clip's request as it is now")
    model: str = Field(description="What made it, by its name: a clip may change model")
    clip: AssetOut | None
    instruction: str = Field(description="What the person asked of this one")
    cost_usd: float
    checked: bool = Field(description="The studio read this clip")
    unseen: list[str] = Field(description="What could not be checked, and why")
    confidence: float | None = Field(description="That a person would keep it; null: unknown")
    defects: list[DefectOut]
    repairs: TakeRepairOut | None = Field(description="What it was made to fix")
    adopted_from: TakeOriginOut | None = Field(description="Filmed in the Lab, there")
    kept_by: Literal["person", "studio"] | None
    error: GenerationErrorOut | None
    created_by: str
    created_at: datetime

    @classmethod
    def of(
        cls,
        take: models.Take,
        generation: models.Generation,
        unit: models.GenerationUnit,
        clip: models.Asset | None,
        *,
        checked: bool,
        unseen: Sequence[str],
        defects: Sequence[DefectOut],
        repairs: TakeRepairOut | None,
        origin: models.Exploration | None,
        kept_by: str | None,
        model: str,
    ) -> TakeOut:
        return cls(
            id=take.id,
            unit_id=take.unit_id,
            generation_id=take.generation_id,
            parent_take_id=take.parent_take_id,
            operator=take.operator,
            status=take.status,
            current=take.cache_key == unit.cache_key,
            model=model,
            clip=None if clip is None else AssetOut.of(clip),
            instruction=generation.instruction,
            cost_usd=float(generation.cost_usd),
            checked=checked,
            unseen=list(unseen),
            confidence=take.take_confidence,
            defects=list(defects),
            repairs=repairs,
            adopted_from=None
            if origin is None
            else TakeOriginOut(id=origin.id, title=origin.title),
            kept_by=None
            if kept_by is None
            else ("studio" if kept_by.startswith("agent:") else "person"),
            error=GenerationErrorOut.model_validate(generation.error) if generation.error else None,
            created_by=generation.created_by,
            created_at=take.created_at,
        )


class ShotWindowOut(BaseModel):
    shot: str
    start_s: float
    end_s: float
    seen: bool = Field(description="Its change of image was seen; else, when it was asked")


class LikenessPointOut(BaseModel):
    at_s: float
    value: float


class LikenessOut(BaseModel):
    """How much somebody looks like their official references, moment after moment."""

    entity: DefectEntityOut
    mean: float
    curve: list[LikenessPointOut]


# What a check that asks nothing to Claude is about.
_CODE_OF = {
    "duration": DefectCode.DURATION_MISMATCH,
    "dialogue": DefectCode.DIALOGUE_MISMATCH,
    "voice": DefectCode.WRONG_SPEAKER,
    "identity": DefectCode.ID_DRIFT,
    "style": DefectCode.STYLE_DRIFT,
    "mark": DefectCode.SPATIAL_MISMATCH,
}


class LookedAtOut(BaseModel):
    """One thing the studio looked at in a clip."""

    kind: str = Field(
        description="duration, extra_cut, dialogue, voice, identity, mark, style, judge"
    )
    code: DefectCode | None = Field(description="What it would have been, had it been wrong")
    shot: str | None
    entity: DefectEntityOut | None
    right: bool | None = Field(description="Null: it could not be told")
    question: str | None = Field(description="As it was asked to Claude")
    seen: str | None = Field(description="What was seen or heard instead")

    @classmethod
    def of(
        cls, r: models.QcCheck, shots: Mapping[UUID, str], names: Mapping[UUID, str]
    ) -> LookedAtOut:
        code = r.details.get("code") or _CODE_OF.get(r.check_type)
        return cls(
            kind=r.check_type,
            code=DefectCode(code) if code else None,
            shot=shots.get(r.shot_id) if r.shot_id else None,
            entity=DefectEntityOut(id=r.entity_id, name=names[r.entity_id])
            if r.entity_id
            else None,
            right=r.passed,
            question=r.details.get("question"),
            seen=None if r.passed else r.details.get("seen") or r.details.get("heard"),
        )


class TakeReadingOut(BaseModel):
    """What the studio read in a take, on the time of the clip (S15)."""

    take_id: UUID
    shots: list[ShotWindowOut]
    likeness: list[LikenessOut] = Field(description="Empty without the service that measures it")
    drift_below: float = Field(description="Under this, somebody does not look like themself")
    looked_at: list[LookedAtOut]


class LabVideoOut(BaseModel):
    """A video of the Lab, seen from a clip of an episode."""

    generation_id: UUID
    asset: AssetOut
    prompt: str
    exploration: TakeOriginOut | None
    from_here: bool = Field(description="Made from a shot of this clip")
    misfit: Misfit | None = Field(description="Why it cannot be a take of this clip")
    created_at: datetime


class LabVideosOut(BaseModel):
    unit_id: UUID
    aspect: Aspect
    duration_s: int
    estimated_usd: float = Field(description="Checking one, as any clip; it is already made")
    confirm_above_usd: float
    videos: list[LabVideoOut] = Field(description="Those that fit first")


def words_of(g: models.Generation) -> str:
    """What a person asked for, names in place of the tags."""
    if g.prompt_doc:
        return PromptDoc.model_validate(g.prompt_doc).plain_text().strip()
    return str(g.spec.get("prompt", ""))


class AdoptIn(_In):
    """A video of the Lab as a take of a clip."""

    unit_id: UUID
    generation_id: UUID
    confirm_usd: float | None = Field(default=None, ge=0)


class ReviewIn(_In):
    """A person's word on something the studio made."""

    item_type: Literal["take"]
    item_id: UUID
    verdict: Literal["accept", "reject"]
    reasons: list[str] = Field(default=[], max_length=20)
    note: str | None = Field(default=None, max_length=2000)


class UnitOut(BaseModel):
    """A clip of an episode: what it holds, and exactly what its model would be asked for."""

    id: UUID
    episode_id: UUID
    key: str
    shots: list[str] = Field(description="Its shots, in order (ep14.sh04)")
    status: str
    duration_s: int
    aspect: Aspect
    backend_id: str
    prompt: str = Field(description="The provider's text, tags placed")
    cache_key: str = Field(description="Changes when, and only when, the request would")
    references: list[PlannedReferenceOut]
    problems: list[ReferenceProblemOut]
    limits: ReferenceLimitsOut
    overrides: list[ReferenceOverride]
    planner_version: str
    estimate: EstimateOut | None = Field(
        description="What making it would cost; none while a reference stands in the way"
    )

    @classmethod
    def of(
        cls,
        compiled: CompiledUnit,
        references: list[PlannedReferenceOut],
        limits: ReferenceLimitsOut,
        estimate: EstimateOut | None,
    ) -> UnitOut:
        row, unit, plan = compiled.row, compiled.unit, compiled.plan
        return cls(
            id=row.id,
            episode_id=row.episode_id,
            key=row.key,
            shots=unit.shot_ids,
            status=row.status,
            duration_s=unit.duration_s,
            aspect=unit.aspect,
            backend_id=row.backend_id,
            prompt=compiled.spec.prompt,
            cache_key=row.cache_key,
            references=references,
            problems=problems_of(plan),
            limits=limits,
            overrides=[ReferenceOverride.model_validate(o) for o in row.reference_overrides],
            planner_version=plan.planner_version,
            estimate=estimate,
        )


class NextTakeOut(BaseModel):
    """What filming a clip now would send. A clip already filmed keeps the request it was made
    from (`UnitOut.references`); its next take is asked the way clips are asked for now, of the
    model in force."""

    model: str = Field(description="The video model that would film it, by its name")
    duration_s: int
    references: list[PlannedReferenceOut]
    problems: list[ReferenceProblemOut]


class ClipOut(BaseModel):
    """A clip of the episode and everything made for it."""

    unit: UnitOut
    next: NextTakeOut
    model: str = Field(description="The video model that films it, by its name")
    launched: bool = Field(description="Asked for, as it is now")
    after: str | None = Field(description="It starts from the last image of this clip")
    waits_for_previous: bool = Field(description="Launched, until that clip is chosen")
    takes: list[TakeOut] = Field(description="The last one first")


class ClipsOut(BaseModel):
    clips: list[ClipOut]
    models: list[str] = Field(description="The video models that film, by their names")


def references_of(
    plan: UnitReferencePlan, assets: Mapping[UUID, models.Asset], names: Mapping[UUID, str]
) -> list[PlannedReferenceOut]:
    tags = tags_by_asset(plan.references)
    return [
        PlannedReferenceOut(
            reference=r,
            tag=tags[r.item.asset_id],
            asset=AssetOut.of(assets[r.item.asset_id]),
            entity_name=names.get(r.item.entity.entity_id) if r.item.entity else None,
        )
        for r in plan.references
    ]


def problems_of(plan: UnitReferencePlan) -> list[ReferenceProblemOut]:
    return [
        ReferenceProblemOut(
            code=p.code, message=p.message, blocking=p.blocking, entity_id=p.entity_id
        )
        for p in plan.problems
    ]


# ------------------------------------------------------------------ the montage and the files
class CutOut(BaseModel):
    """A shot in the film, or what a person put between two of them."""

    shot_id: UUID | None
    key: str
    unit_key: str
    start_s: float
    seconds: float
    lines: list[DialogueLine]


class CaptionOut(BaseModel):
    start_s: float
    end_s: float
    lines: list[str]


class OpeningOut(BaseModel):
    key: Literal["direct", "close", "moment"]
    preview: AssetOut | None = Field(description="A light copy to watch; null: being made")


class ExportFileOut(BaseModel):
    key: Literal["direct", "close", "moment", "clean", "subtitles", "timeline"]
    name: str
    asset: AssetOut


class ProposedReferenceOut(BaseModel):
    """An image of the episode proposed as a reference: a person approves it or not."""

    item_id: UUID
    entity_id: UUID
    entity_name: str
    status: CapsuleStatus
    asset: AssetOut
    shot_key: str
    identity: float | None = Field(description="Likeness to the official images; null: unknown")


class MontageOut(BaseModel):
    complete: bool = Field(description="Every clip is chosen")
    fps: int
    aspect: str
    seconds: float
    cuts: list[CutOut] = Field(description="Empty until the film is assembled")
    captions: list[CaptionOut]
    openings: list[OpeningOut]
    opening_s: float = Field(description="How long an opening lasts")
    moment_shot_id: UUID | None
    moment_chosen: bool = Field(description="By a person; else the studio chose it")
    released: bool
    files: list[ExportFileOut]
    proposed: list[ProposedReferenceOut]
    version: int = Field(description="The montage a person made; 0: the studio's own")
    draft: bool = Field(description="Changes wait on the editing table")
    editable: bool = Field(description="The editing table can change it")


class MontagePatch(_In):
    moment_shot_id: UUID | None = Field(description="null: the studio chooses the strong moment")


# ------------------------------------------------------------------ the editing table (ADR 0026)
class SpokenWordOut(BaseModel):
    text: str
    start_s: float
    end_s: float


class ChunkOut(BaseModel):
    """What a subtitle shows at once: rows of words, with the time of each in the clip."""

    line_id: str
    rows: list[list[SpokenWordOut]]


class EditTakeOut(BaseModel):
    """A clip of the episode that can go in the film."""

    take_id: UUID
    unit_id: UUID
    unit_key: str
    number: int = Field(description="Among the takes of its clip, the first one made is 1")
    kept: bool
    asset: AssetOut
    shot_ids: list[UUID]
    said: list[ChunkOut]
    action_end_s: float | None = Field(
        description="When the gesture of its last shot is over, as Claude saw it"
    )


class EditShotOut(BaseModel):
    id: UUID
    key: str
    unit_key: str
    place_id: UUID = Field(description="Where it happens: one light for the shots there")
    description: str
    seconds: float = Field(description="The length the storyboard gave it")


class EditVersionOut(BaseModel):
    number: int
    by: str
    at: datetime
    seconds: float | None = Field(description="null: the studio's own montage")


class EditSettingsOut(BaseModel):
    """What the browser needs to play the film exactly as it will be made."""

    max_s: float
    hold_s: float = Field(description="What is kept of a clip once its gesture is over")
    fade_s: float
    overlap_s: float
    duck_db: float
    duck_ramp_s: float
    duck_gap_s: float
    frame_gap: float
    match: MatchConfig
    captions: CaptionsConfig


class FilmEditOut(BaseModel):
    """The editing table of an episode."""

    status: EpisodeStatus
    editable: bool
    aspect: str
    edit: FilmEdit
    automatic: FilmEdit = Field(description="The montage the studio makes by itself")
    film: FilmEdit = Field(description="The one the episode has now")
    revision: int = Field(description="Of the draft, to send back when saving; 0: no draft")
    changed: bool = Field(description="It is not the film of the episode")
    in_use: int = Field(description="The last version put in use; 0: none")
    versions: list[EditVersionOut]
    takes: list[EditTakeOut]
    media: list[AssetOut] = Field(description="The other files it uses")
    shots: list[EditShotOut]
    settings: EditSettingsOut


class FilmEditIn(_In):
    revision: int = Field(ge=0)
    edit: FilmEdit


class RevisionIn(_In):
    revision: int = Field(ge=0)


class SavedEditOut(BaseModel):
    revision: int
