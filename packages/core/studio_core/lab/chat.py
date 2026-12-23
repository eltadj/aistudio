"""Claude's panel in the Lab and the library (docs/plan.md 14 and 17.3, revision 2; L1-12).

A turn is one structured answer of the art director, through BudgetGuard like every Claude
action: a reply for the creator and, when asked, cards.

    comparison  the attached images compared, each by number, with a verdict
    generation  1 to `chat.max_variants` prompts, each planned (`plan_prompt`) and priced
                as the composer would, waiting for the creator's « Lancer »; a new image, a
                video, or a modification of an attached image (`edits_image`, ST-22), framed
                like the image it starts from

What the agent sees is what the creator shows it: the message (mentions bound to entities),
the selection (entities, outputs and capsule references; their images sent in vision, at
most `assist.max_images`), the exploration with the entity it is about and its profile, and
the conversation so far. Its tools that
write become cards: nothing is launched, applied or approved by the agent, in any mode.
The conversation is kept per universe, workspace and exploration (`chat_messages`). In
production Claude is the showrunner of the episode on screen: `production/chat.py` (M5-06),
whose cards are kept here with the others.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.structured import AgentRun, CheckFailed, estimate_call, run_structured
from studio_core.assets import AssetService
from studio_core.config import LabPresetsConfig, LLMConfig, UiConfig
from studio_core.db import models
from studio_core.errors import (
    BudgetExceeded,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
    ProviderUnavailable,
    StudioError,
)
from studio_core.ir.base import EntityRef
from studio_core.ir.lab import EntityProfile, GenerationSpec
from studio_core.ir.prompt import MentionSegment, PromptDoc
from studio_core.ir.story import StoryIR
from studio_core.lab.assist import AssistService, marked_text, parse_marked
from studio_core.lab.explorations import Brief, ExplorationService, Mode
from studio_core.lab.generations import GenerationService
from studio_core.lab.image_model import ImageModels, kept_manner
from studio_core.lab.planning import plan_prompt
from studio_core.ledger.lint.base import LintFinding
from studio_core.logging import get_logger
from studio_core.mentions import resolve_prompt
from studio_core.providers.base import ModelCapabilities
from studio_core.providers.budget import BudgetGuard, Estimate
from studio_core.providers.llm import LLMCall
from studio_core.providers.params import check_params, frame_of, framed_like

log = get_logger("lab.chat")

Workspace = Literal["lab", "world", "production"]
SelectedKind = Literal["entity", "output", "reference", "shot"]
CardMedia = Literal["image", "video"]
PURPOSE = "chat.lab"


# ------------------------------------------------------------------ answer (schema sent)
class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VariantAnswer(_Answer):
    label: str
    prompt: str


class GenerationAnswer(_Answer):
    media: CardMedia
    edits_image: int | None  # the attached image these variants modify; None: new ones
    rationale: str
    variants: list[VariantAnswer]


class ComparisonItemAnswer(_Answer):
    image: int
    strengths: str
    weaknesses: str


class ComparisonAnswer(_Answer):
    criteria: list[str]
    items: list[ComparisonItemAnswer]
    verdict: str
    preferred_image: int | None


class ChatAnswer(_Answer):
    text: str
    comparison: ComparisonAnswer | None
    generation: GenerationAnswer | None


# ------------------------------------------------------------------ stored content
class _Stored(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ComparedImage(_Stored):
    item_kind: Literal["output", "reference"]
    item_id: UUID
    asset_id: UUID
    label: str
    strengths: str
    weaknesses: str


class ComparisonCard(_Stored):
    kind: Literal["comparison"] = "comparison"
    criteria: list[str]
    items: list[ComparedImage]
    verdict: str
    preferred_asset_id: UUID | None = None


class CardProblem(_Stored):
    code: str
    message: str
    blocking: bool = False


class CardVariant(_Stored):
    label: str
    prompt_doc: PromptDoc
    spec: GenerationSpec | None  # None: it could not be planned (see problems)
    estimated_usd: float
    problems: list[CardProblem] = []
    generation_id: UUID | None = None  # once launched

    @property
    def launchable(self) -> bool:
        return self.spec is not None and not any(p.blocking for p in self.problems)


class CardSource(_Stored):
    """The image a card modifies (ST-22)."""

    item_kind: Literal["output", "reference"]
    item_id: UUID
    asset_id: UUID


class GenerationCard(_Stored):
    kind: Literal["generation"] = "generation"
    rationale: str
    media: CardMedia
    operator: Literal["generate", "edit"] = "generate"
    source: CardSource | None = None  # with `edit`
    backend_id: str
    model: str
    exploration_id: UUID | None  # None until launched, for a card asked in the library
    variants: list[CardVariant]
    launched_at: datetime | None = None
    launched_by: str | None = None

    @property
    def estimated_usd(self) -> Decimal:
        return sum(
            (Decimal(str(v.estimated_usd)) for v in self.variants if v.launchable), Decimal(0)
        )


class AutopilotCard(_Stored):
    """A stop of the Autopilot (L2-09): what to do is read from the run itself."""

    kind: Literal["autopilot"] = "autopilot"
    run_id: UUID
    reason: str
    step: str


CardDecision = Literal["approved", "used", "refused"]


class _Decided(_Stored):
    """A proposal of the showrunner: the episode stays as it is until a person decides."""

    decision: CardDecision | None = None
    decided_at: datetime | None = None
    decided_by: str | None = None


class ScriptCard(_Decided):
    """A script (M5-06): `used` puts it under review, `approved` also passes its gate."""

    kind: Literal["script"] = "script"
    story: StoryIR
    before: StoryIR | None  # the script it was written from
    findings: list[LintFinding] = []


class CardWayOut(_Stored):
    label: str
    intent: str


class ConflictCard(_Stored):
    """What was asked contradicts the canon: why, and two other things to ask."""

    kind: Literal["conflict"] = "conflict"
    explanation: str
    options: list[CardWayOut]


class CardShot(_Stored):
    id: UUID
    number: int


class RedoCard(_Decided):
    """Images or clips of some shots, or the whole shot list, to make again: `approved`
    launches it."""

    kind: Literal["redo"] = "redo"
    step: Literal["shots", "storyboard", "clips"]
    shots: list[CardShot]
    note: str


Card = Annotated[
    ComparisonCard | GenerationCard | AutopilotCard | ScriptCard | ConflictCard | RedoCard,
    Field(discriminator="kind"),
]


class SelectedRef(_Stored):
    kind: SelectedKind
    id: UUID


class UserContent(_Stored):
    prompt_doc: PromptDoc
    text: str
    mode: Mode


class AssistantContent(_Stored):
    text: str
    cards: list[Card] = []
    model: str
    attempts: int
    cost_usd: float
    trace_id: str


class Selection(_Stored):
    items: list[SelectedRef] = []


# ------------------------------------------------------------------ turn
@dataclass(frozen=True)
class ChatScope:
    universe_id: UUID
    workspace: Workspace
    exploration_id: UUID | None = None
    episode_id: UUID | None = None


@dataclass(frozen=True)
class SentImage:
    kind: Literal["output", "reference"]
    id: UUID
    asset_id: UUID  # the image sent (a video's poster)
    label: str
    width: int | None = None
    height: int | None = None
    still: bool = True  # an image, not the poster of a video: it can be modified


@dataclass(frozen=True)
class Turn:
    """What a person says, ready to price or answer; plain data, usable from another session."""

    scope: ChatScope
    mode: Mode
    message: PromptDoc
    selection: Selection


@dataclass(frozen=True)
class PreparedTurn(Turn):
    call: LLMCall
    images: list[SentImage]
    mentions: dict[str, MentionSegment]


@dataclass(frozen=True)
class CheckedVariant:
    label: str
    prompt_doc: PromptDoc


@dataclass(frozen=True)
class CheckedAnswer:
    text: str
    comparison: ComparisonAnswer | None
    media: CardMedia | None
    rationale: str
    variants: list[CheckedVariant]
    edits: SentImage | None = None


@dataclass(frozen=True)
class Launched:
    message: models.ChatMessage
    generations: list[models.Generation]


def thread_filter(scope: ChatScope) -> list[Any]:
    """The messages of one conversation."""
    m = models.ChatMessage
    return [
        m.universe_id == scope.universe_id,
        m.workspace == scope.workspace,
        m.exploration_id.is_(None)
        if scope.exploration_id is None
        else m.exploration_id == scope.exploration_id,
        m.episode_id.is_(None) if scope.episode_id is None else m.episode_id == scope.episode_id,
    ]


def message_text(message: models.ChatMessage) -> str:
    """What a stored message says, as the next turns read it back."""
    if message.role == "user":
        return UserContent.model_validate(message.content).text
    content = AssistantContent.model_validate(message.content)
    parts = [content.text]
    for card in content.cards:
        if isinstance(card, ComparisonCard):
            parts.append(f"[comparison card: {card.verdict}]")
        elif isinstance(card, AutopilotCard):
            parts.append(f"[the Autopilot stopped: {card.reason}]")
        elif isinstance(card, ConflictCard):
            ways = "; ".join(o.label for o in card.options)
            parts.append(f"[conflict with the canon: {card.explanation} Ways out: {ways}]")
        elif isinstance(card, ScriptCard):
            state = card.decision or "not decided"
            parts.append(f"[script proposed, {card.story.title!r}: {state}]")
        elif isinstance(card, RedoCard):
            state = card.decision or "not decided"
            about = ", ".join(str(i.number) for i in card.shots) or "all"
            parts.append(f"[proposed to redo {card.step}, shots {about}, {card.note!r}: {state}]")
        else:
            labels = "; ".join(v.label for v in card.variants)
            done = "launched" if card.launched_at else "not launched"
            parts.append(f"[generation card, {card.media}, {done}: {labels}]")
    return "\n".join(p for p in parts if p)


def new_message(
    scope: ChatScope, role: str, content: _Stored, selection: Selection | None
) -> models.ChatMessage:
    return models.ChatMessage(
        universe_id=scope.universe_id,
        episode_id=scope.episode_id,
        exploration_id=scope.exploration_id,
        workspace=scope.workspace,
        role=role,
        content=content.model_dump(mode="json"),
        selection=None if selection is None else selection.model_dump(mode="json"),
    )


async def store_user(session: AsyncSession, turn: Turn) -> models.ChatMessage:
    """The person's message, as they wrote it."""
    message = new_message(
        turn.scope,
        "user",
        UserContent(
            prompt_doc=turn.message, text=turn.message.plain_text().strip(), mode=turn.mode
        ),
        turn.selection,
    )
    session.add(message)
    await session.flush()
    return message


async def conversation(
    session: AsyncSession, scope: ChatScope, *, limit: int | None = None
) -> list[models.ChatMessage]:
    """The conversation, oldest first (the last `limit` messages when given)."""
    stmt = (
        select(models.ChatMessage)
        .where(*thread_filter(scope))
        .order_by(models.ChatMessage.created_at.desc(), models.ChatMessage.id.desc())
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(reversed((await session.scalars(stmt)).all()))


def clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class ChatService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        assist: AssistService,
        generations: GenerationService,
        assets: AssetService,
        budget: BudgetGuard,
        config: LLMConfig,
        presets: LabPresetsConfig,
        ui: UiConfig,
        models_by_media: Mapping[str, ModelCapabilities],
    ) -> None:
        self.session = session
        self.assist = assist
        self.generations = generations
        self.assets = assets
        self.budget = budget
        self.config = config
        self.presets = presets
        self.ui = ui
        self.models_by_media = models_by_media

    # -------------------------------------------------------------- prepare
    async def prepare(
        self,
        scope: ChatScope,
        message: PromptDoc,
        selection: Sequence[SelectedRef],
        *,
        mode: Mode = "copilot",
        allow_empty: bool = False,
    ) -> PreparedTurn:
        """Check and gather everything a turn sends; nothing is written or spent."""
        if scope.workspace != "lab":
            raise InvalidInput(
                "Claude answers in the Lab, the library and an episode", field="workspace"
            )
        universe = await self.assist.universe(scope.universe_id)
        exploration = None
        if scope.exploration_id is not None:
            exploration = await ExplorationService(self.session, self.ui).get(scope.exploration_id)
            if exploration.universe_id != universe.id:
                raise NotFound(f"exploration {scope.exploration_id} is not in this universe")
        resolved = (await resolve_prompt(self.session, universe.id, message)).prompt
        text = resolved.plain_text().strip()
        if not text and not allow_empty:
            raise InvalidInput("the message is empty", field="message")
        if len(text) > self.config.chat.max_message_chars:
            raise InvalidInput(
                f"{len(text)} characters: at most {self.config.chat.max_message_chars}",
                field="message",
            )
        picked = Selection(items=list({(s.kind, s.id): s for s in selection}.values()))
        entities, images, image_notes = await self._selection(universe.id, picked)

        mentions: dict[str, MentionSegment] = {}
        for segment in resolved.segments:
            if isinstance(segment, MentionSegment):
                mentions.setdefault(segment.entity.slug, segment)
        mentioned = await self._entities([m.entity.entity_id for m in mentions.values()])
        for entity in [*mentioned, *entities]:
            mentions.setdefault(
                entity.slug,
                MentionSegment(
                    entity=EntityRef(entity_id=entity.id, slug=entity.slug), label=entity.name
                ),
            )
        by_id = {e.id: e for e in [*mentioned, *entities]}
        # What the exploration is about is always known, even when nothing names it (ST-22).
        subject = None
        if exploration is not None and exploration.entity_id is not None:
            [about] = await self._entities([exploration.entity_id])
            by_id[about.id] = about
            mentions.setdefault(
                about.slug,
                MentionSegment(
                    entity=EntityRef(entity_id=about.id, slug=about.slug), label=about.name
                ),
            )
            subject = {"slug": about.slug, "name": about.name, **await self._profile(about.id)}
        sent = await self.assist.images([i.asset_id for i in images])
        history = await conversation(self.session, scope, limit=self.config.chat.history_messages)
        prompt = self.assist.prompts.render(
            "chat/lab.md",
            exploration=None
            if exploration is None
            else {
                "title": exploration.title,
                "brief": Brief.model_validate(exploration.brief).prompt.plain_text().strip(),
            },
            subject=subject,
            entities=[
                {
                    "slug": m.entity.slug,
                    "name": m.label,
                    "kind": by_id[m.entity.entity_id].kind,
                    "lifecycle": by_id[m.entity.entity_id].lifecycle,
                    "description": by_id[m.entity.entity_id].description_short,
                }
                for m in mentions.values()
                if m.entity.entity_id in by_id
            ],
            images=image_notes,
            history=[
                {"role": h.role, "text": clip(message_text(h), self.config.chat.history_chars)}
                for h in history
            ],
            message=marked_text(resolved),
            media=sorted(self.models_by_media),
            can_edit=self._can_edit(),
            max_variants=self.config.chat.max_variants,
            mode=mode,
            language_name=self.config.assist.creator_language,
        )
        chat = self.config.chat
        call = LLMCall(
            purpose=PURPOSE,
            model=self.assist.models.for_agent(chat.agent),
            system=await self.assist.art_director(universe, mode),
            prompt=prompt,
            max_tokens=chat.max_tokens,
            effort=chat.effort,
            images=tuple(sent),
            metadata={
                "trace_id": str(uuid.uuid4()),
                "trace_name": PURPOSE,
                "universe_id": str(universe.id),
                **({"exploration_id": str(exploration.id)} if exploration else {}),
            },
        )
        return PreparedTurn(
            scope=scope,
            mode=mode,
            message=resolved,
            selection=picked,
            call=call,
            images=images,
            mentions=mentions,
        )

    def _can_edit(self) -> bool:
        image = self.models_by_media.get("image")
        return image is not None and "edit" in image.operators

    async def _profile(self, entity_id: UUID) -> dict[str, Any]:
        """What the latest profile says of an entity: what never changes, what may, what is
        forbidden."""
        rev = models.EntityProfile
        row = await self.session.scalar(
            select(rev).where(rev.entity_id == entity_id).order_by(rev.revision.desc()).limit(1)
        )
        if row is None:
            return {"core": {}, "surface": {}, "donts": []}
        profile = EntityProfile.model_validate(row.profile)
        return {"core": profile.core, "surface": profile.surface, "donts": profile.donts}

    async def _entities(self, ids: Sequence[UUID]) -> list[models.Entity]:
        if not ids:
            return []
        rows = {
            e.id: e
            for e in await self.session.scalars(
                select(models.Entity).where(models.Entity.id.in_(ids))
            )
        }
        return [rows[i] for i in ids if i in rows]

    async def _selection(
        self, universe_id: UUID, selection: Selection
    ) -> tuple[list[models.Entity], list[SentImage], list[dict[str, Any]]]:
        """The selected entities, and the images of the selected outputs and references
        (a video by its poster), each with what the agent reads about it."""
        ids = {
            kind: [s.id for s in selection.items if s.kind == kind]
            for kind in ("entity", "output", "reference")
        }
        entities = await self._entities(ids["entity"])
        if len(entities) != len(ids["entity"]) or any(
            e.universe_id != universe_id for e in entities
        ):
            raise NotFound("a selected entity is not in this universe")

        found: dict[tuple[str, UUID], tuple[UUID, str, str | None]] = {}  # asset, what, prompt
        known = {e.id for e in entities}
        if ids["output"]:
            rows = (
                await self.session.execute(
                    select(models.GenerationOutput, models.Generation)
                    .join(
                        models.Generation,
                        models.Generation.id == models.GenerationOutput.generation_id,
                    )
                    .where(models.GenerationOutput.id.in_(ids["output"]))
                )
            ).all()
            for output, generation in rows:
                if generation.universe_id != universe_id:
                    continue
                spec = GenerationSpec.model_validate(generation.spec)
                prompt = (
                    PromptDoc.model_validate(generation.prompt_doc).plain_text()
                    if generation.prompt_doc
                    else spec.prompt
                )
                cells = [str(c["label"]) for c in (generation.sheet or {}).get("cells", [])]
                found[("output", output.id)] = (
                    output.asset_id,
                    f"output {output.index + 1} of a {generation.media} generation "
                    f"({generation.model})" + (f", {cells[0]!r} of the sheet" if cells else ""),
                    prompt.strip() or None,
                )
        if ids["reference"]:
            items = (
                await self.session.execute(
                    select(models.CapsuleItem, models.Entity)
                    .join(models.Entity, models.Entity.id == models.CapsuleItem.entity_id)
                    .where(models.CapsuleItem.id.in_(ids["reference"]))
                )
            ).all()
            for item, entity in items:
                if entity.universe_id != universe_id:
                    continue
                anchor = ", anchor" if item.is_anchor else ""
                found[("reference", item.id)] = (
                    item.asset_id,
                    f"{item.role} reference of {entity.name} ({item.status}{anchor})",
                    None,
                )
                if entity.id not in known:  # its entity can be named without a mention
                    known.add(entity.id)
                    entities.append(entity)
        missing = [
            str(s.id) for s in selection.items if s.kind != "entity" and (s.kind, s.id) not in found
        ]
        if missing:
            raise NotFound(f"selected items not found in this universe: {', '.join(missing)}")

        assets = {
            a.id: a
            for a in await self.session.scalars(
                select(models.Asset).where(models.Asset.id.in_([v[0] for v in found.values()]))
            )
        }
        images: list[SentImage] = []
        notes: list[dict[str, Any]] = []
        for s in selection.items:
            if s.kind == "entity":
                continue
            asset_id, what, made_from = found[(s.kind, s.id)]
            asset = assets[asset_id]
            sent_id: UUID | None = asset.id if asset.kind == "image" else None
            if sent_id is None and asset.meta.get("thumbnail_asset_id"):
                sent_id = UUID(str(asset.meta["thumbnail_asset_id"]))
                what += ", shown by its poster"
            if sent_id is None:
                continue  # a sound: nothing to look at
            kind: Literal["output", "reference"] = "output" if s.kind == "output" else "reference"
            images.append(
                SentImage(
                    kind=kind,
                    id=s.id,
                    asset_id=sent_id,
                    label=what,
                    width=asset.width,
                    height=asset.height,
                    still=asset.kind == "image",
                )
            )
            notes.append({"what": what, "prompt": made_from})
        if len(images) > self.config.assist.max_images:
            raise InvalidInput(
                f"{len(images)} images selected: Claude looks at "
                f"{self.config.assist.max_images} at most",
                field="selection",
            )
        return entities, images, notes

    # -------------------------------------------------------------- price
    def estimate_usd(self, turn: PreparedTurn) -> Decimal:
        """What one attempt of the turn reserves."""
        return estimate_call(turn.call, self.config, ChatAnswer)

    async def check_budget(self, turn: PreparedTurn, confirm_usd: float | None) -> Estimate:
        estimate = await self.budget.estimate_usd(
            self.estimate_usd(turn), confirm_above_usd=self.ui.confirm_above_usd, scope="lab"
        )
        estimate.check_confirmation(confirm_usd)
        if (cap := estimate.blocking) is not None:
            raise BudgetExceeded(
                f"{cap.scope} cap: {estimate.usd} $ asked, {cap.remaining_usd} $ left",
                scope=cap.scope,
                requested_usd=str(estimate.usd),
                remaining_usd=str(cap.remaining_usd),
            )
        return estimate

    # -------------------------------------------------------------- record and answer
    def _check(self, turn: PreparedTurn) -> Any:
        count = len(turn.images)
        refs = [i.asset_id for i in turn.images]
        chat = self.config.chat

        def check(answer: ChatAnswer) -> CheckedAnswer:
            errors: list[str] = []
            if not answer.text.strip():
                errors.append("text: must not be empty")
            if (c := answer.comparison) is not None:
                indexes = [i.image for i in c.items]
                if count < 2:
                    errors.append("comparison: fewer than two images are attached; give null")
                elif len(c.items) < 2:
                    errors.append("comparison: compare at least two images")
                if any(not 1 <= i <= count for i in indexes) or len(set(indexes)) != len(indexes):
                    errors.append(f"comparison.items: each image once, numbered 1 to {count}")
                if c.preferred_image is not None and c.preferred_image not in indexes:
                    errors.append("comparison.preferred_image: one of the images compared, or null")
            variants: list[CheckedVariant] = []
            media: CardMedia | None = None
            rationale = ""
            edits: SentImage | None = None
            if (g := answer.generation) is not None:
                media, rationale = g.media, g.rationale.strip()
                if (n := g.edits_image) is not None:
                    if not 1 <= n <= count:
                        errors.append(f"generation.edits_image: an image numbered 1 to {count}")
                    elif media != "image" or not self._can_edit():
                        errors.append("generation.edits_image: only an image is modified; null")
                    elif not turn.images[n - 1].still:
                        errors.append(
                            f"generation.edits_image: image {n} is the poster of a video; null"
                        )
                    else:
                        edits = turn.images[n - 1]
                if media not in self.models_by_media:
                    known = ", ".join(sorted(self.models_by_media)) or "none"
                    errors.append(f"generation.media: no {media} model here (available: {known})")
                if not 1 <= len(g.variants) <= chat.max_variants:
                    errors.append(f"generation.variants: 1 to {chat.max_variants} variants")
                for n, v in enumerate(g.variants, start=1):
                    if not v.label.strip():
                        errors.append(f"generation.variants[{n}].label: must not be empty")
                    written = v.prompt.strip()
                    if g.edits_image is not None:
                        # The source goes first by itself: naming it would send it twice.
                        written = written.replace(f"[[ref:{g.edits_image}]]", "this image")
                    try:
                        doc = parse_marked(
                            written, mentions=turn.mentions, refs=refs, language="en"
                        )
                    except CheckFailed as exc:
                        errors.extend(f"generation.variants[{n}].{e}" for e in exc.errors)
                        continue
                    variants.append(CheckedVariant(label=v.label.strip(), prompt_doc=doc))
            if errors:
                raise CheckFailed(errors)
            return CheckedAnswer(
                text=answer.text.strip(),
                comparison=answer.comparison,
                media=media,
                rationale=rationale,
                variants=variants,
                edits=edits,
            )

        return check

    async def run(self, turn: PreparedTurn) -> AgentRun[CheckedAnswer]:
        if self.assist.llm is None:
            raise ProviderUnavailable(
                "Claude is not configured here (ANTHROPIC_API_KEY is not set)", retryable=False
            )
        result: AgentRun[CheckedAnswer] = await run_structured(
            self.assist.llm,
            self.budget,
            self.config,
            turn.call,
            ChatAnswer,
            check=self._check(turn),
            what="a usable answer",
            max_attempts=self.config.assist.max_attempts,
            scope="lab",
        )
        return result

    async def answer(self, turn: PreparedTurn) -> models.ChatMessage:
        """Run the turn, turn its proposals into cards and store the reply."""
        run = await self.run(turn)
        checked = run.output
        cards: list[ComparisonCard | GenerationCard] = []
        if checked.comparison is not None:
            cards.append(self._comparison(turn, checked.comparison))
        if checked.media is not None and checked.variants:
            cards.append(await self._generation(turn, checked))
        content = AssistantContent(
            text=checked.text,
            cards=cards,
            model=run.model,
            attempts=run.attempts,
            cost_usd=float(run.cost_usd),
            trace_id=run.trace_id,
        )
        message = new_message(turn.scope, "assistant", content, None)
        self.session.add(message)
        await self.session.flush()
        log.info(
            "chat.answered",
            universe_id=str(turn.scope.universe_id),
            exploration_id=str(turn.scope.exploration_id) if turn.scope.exploration_id else None,
            cards=[c.kind for c in cards],
            cost_usd=str(run.cost_usd),
        )
        return message

    def _comparison(self, turn: PreparedTurn, answer: ComparisonAnswer) -> ComparisonCard:
        items = []
        for item in answer.items:
            image = turn.images[item.image - 1]
            items.append(
                ComparedImage(
                    item_kind=image.kind,
                    item_id=image.id,
                    asset_id=image.asset_id,
                    label=f"Image {item.image}",
                    strengths=item.strengths.strip(),
                    weaknesses=item.weaknesses.strip(),
                )
            )
        preferred = (
            None
            if answer.preferred_image is None
            else turn.images[answer.preferred_image - 1].asset_id
        )
        return ComparisonCard(
            criteria=[c.strip() for c in answer.criteria if c.strip()],
            items=items,
            verdict=answer.verdict.strip(),
            preferred_asset_id=preferred,
        )

    async def _maker(self, media: CardMedia) -> tuple[ModelCapabilities, Mapping[str, Any]]:
        """What makes a card: the image model a person works with, as they set it, else the
        first video model."""
        if media == "image":
            choice = await ImageModels(self.session, self.generations.backends).current()
            return choice.model, choice.manner
        return self.models_by_media[media], {}

    async def _variant(
        self,
        variant: tuple[str, PromptDoc],
        caps: ModelCapabilities,
        manner: Mapping[str, Any],
        frame: tuple[int, int] | None,
        *,
        universe_id: UUID,
        exploration_id: UUID | None,
        source_asset_id: UUID | None,
    ) -> CardVariant:
        """One way of a card, planned and priced for this model; or why it cannot be."""
        label, prompt_doc = variant
        operator: Literal["generate", "edit"] = "generate" if source_asset_id is None else "edit"
        shape = {} if frame is None else framed_like(caps.params, *frame, operator)
        asked = {**kept_manner(caps, manner, operator), **shape}
        try:
            planned = await plan_prompt(
                self.session,
                assets=self.assets,
                presets=self.presets,
                ui=self.ui,
                caps=caps,
                universe_id=universe_id,
                prompt_doc=prompt_doc,
                operator=operator,
                exploration_id=exploration_id,
            )
            spec = GenerationSpec(
                media="image" if caps.kind == "image" else "video",
                operator=operator,
                backend_id=caps.backend_id,
                prompt=planned.prompt,
                references=planned.references,
                params=check_params(caps.params, asked, operator).params,
                n_outputs=min(self.config.chat.outputs_per_variant, caps.max_outputs),
                source_asset_id=source_asset_id,
                planner_version=planned.plan.planner_version,
            )
            priced = await self.generations.price(spec)
        except StudioError as exc:
            return CardVariant(
                label=label,
                prompt_doc=prompt_doc,
                spec=None,
                estimated_usd=0.0,
                problems=[CardProblem(code=exc.code, message=exc.detail, blocking=True)],
            )
        return CardVariant(
            label=label,
            prompt_doc=planned.prompt_doc,
            spec=priced.spec,
            estimated_usd=float(priced.usd),
            problems=[
                CardProblem(code=p.code, message=p.message, blocking=p.blocking)
                for p in planned.plan.problems
            ],
        )

    async def _generation(self, turn: PreparedTurn, checked: CheckedAnswer) -> GenerationCard:
        assert checked.media is not None
        caps, manner = await self._maker(checked.media)
        source = checked.edits
        variants = []
        for variant in checked.variants:
            # A new image or video keeps the frame of the image it starts from.
            guides = variant.prompt_doc.ref_asset_ids()
            like = next((i for i in turn.images if not guides or i.asset_id in guides), None)
            variants.append(
                await self._variant(
                    (variant.label, variant.prompt_doc),
                    caps,
                    manner,
                    (like.width, like.height) if like and like.width and like.height else None,
                    universe_id=turn.scope.universe_id,
                    exploration_id=turn.scope.exploration_id,
                    source_asset_id=None if source is None else source.asset_id,
                )
            )
        return GenerationCard(
            rationale=checked.rationale,
            media=checked.media,
            operator="generate" if source is None else "edit",
            source=None
            if source is None
            else CardSource(item_kind=source.kind, item_id=source.id, asset_id=source.asset_id),
            backend_id=caps.backend_id,
            model=caps.label or caps.model or caps.backend_id,
            exploration_id=turn.scope.exploration_id,
            variants=variants,
        )

    # -------------------------------------------------------------- cards
    async def card_estimate(self, card: GenerationCard) -> Estimate:
        """What launching a card would cost now, against the caps."""
        return await self.budget.estimate_usd(
            card.estimated_usd, confirm_above_usd=self.ui.confirm_above_usd, scope="lab"
        )

    async def _card(
        self, message_id: UUID, card_index: int
    ) -> tuple[models.ChatMessage, AssistantContent, GenerationCard]:
        """A generation card nobody launched yet, its message locked."""
        message = await self.session.scalar(
            select(models.ChatMessage).where(models.ChatMessage.id == message_id).with_for_update()
        )
        if message is None or message.role != "assistant":
            raise NotFound(f"no answer of Claude {message_id}")
        content = AssistantContent.model_validate(message.content)
        if not 0 <= card_index < len(content.cards):
            raise NotFound(f"answer {message_id} has no card {card_index}")
        card = content.cards[card_index]
        if not isinstance(card, GenerationCard):
            raise InvalidInput(f"card {card_index} is a {card.kind} card: nothing to launch")
        if card.launched_at is not None:
            raise InvalidStateTransition(
                "this card was launched already", launched_by=card.launched_by
            )
        return message, content, card

    async def change_model(
        self, message_id: UUID, card_index: int, backend_id: str, manner: Mapping[str, Any]
    ) -> models.ChatMessage:
        """The images of a card made by another model, or working otherwise: its variants are
        planned and priced again, their words and their frame stay (ST-35)."""
        message, content, card = await self._card(message_id, card_index)
        if card.media != "image":
            raise InvalidInput("only the model of images is chosen here", field="backend_id")
        choice = await ImageModels(self.session, self.generations.backends).of(backend_id, manner)
        caps = choice.model
        if caps.kind != "image" or card.operator not in caps.operators:
            raise InvalidInput(f"{choice.label} does not do this", field="backend_id")
        variants = [
            await self._variant(
                (v.label, v.prompt_doc),
                caps,
                choice.manner,
                frame_of(v.spec.params) if v.spec else None,
                universe_id=message.universe_id,
                exploration_id=card.exploration_id,
                source_asset_id=card.source.asset_id if card.source else None,
            )
            for v in card.variants
        ]
        cards = list(content.cards)
        cards[card_index] = card.model_copy(
            update={"variants": variants, "backend_id": backend_id, "model": choice.label}
        )
        message.content = content.model_copy(update={"cards": cards}).model_dump(mode="json")
        await self.session.flush()
        return message

    async def launch(
        self, message_id: UUID, card_index: int, *, confirm_usd: float | None, created_by: str
    ) -> Launched:
        """Launch the variants of a generation card, as planned when it was shown. Above
        `confirm_above_usd` (the card's total), the person confirms at least the total."""
        message, content, card = await self._card(message_id, card_index)
        ready = [n for n, v in enumerate(card.variants) if v.launchable]
        if not ready:
            raise InvalidInput("no variant of this card can be launched (see its problems)")
        explorations = ExplorationService(self.session, self.ui)
        priced = {}
        for n in ready:
            spec = card.variants[n].spec
            assert spec is not None
            priced[n] = await self.generations.price(spec)
        total = sum((p.usd for p in priced.values()), Decimal(0))
        estimate = await self.budget.estimate_usd(
            total, confirm_above_usd=self.ui.confirm_above_usd, scope="lab"
        )
        estimate.check_confirmation(confirm_usd)
        if (cap := estimate.blocking) is not None:
            raise BudgetExceeded(
                f"{cap.scope} cap: {estimate.usd} $ asked, {cap.remaining_usd} $ left",
                scope=cap.scope,
                requested_usd=str(estimate.usd),
                remaining_usd=str(cap.remaining_usd),
            )
        if card.exploration_id is not None:
            exploration = await explorations.get(card.exploration_id, lock=True)
        else:
            # Asked from the library (ST-22): the generations open their own exploration, named
            # after the entity they show.
            shown = next((m for n in ready for m in card.variants[n].prompt_doc.mentioned()), None)
            exploration = await explorations.create(
                message.universe_id,
                "free",
                created_by=created_by,
                entity_id=None if shown is None else shown.entity_id,
            )
        launched: list[models.Generation] = []
        variants = list(card.variants)
        for n in ready:
            generation = await self.generations.create(
                exploration,
                priced[n],
                created_by=created_by,
                prompt_doc=variants[n].prompt_doc,
                source_output_id=card.source.item_id
                if card.source is not None and card.source.item_kind == "output"
                else None,
            )
            variants[n] = variants[n].model_copy(update={"generation_id": generation.id})
            launched.append(generation)
        cards = list(content.cards)
        cards[card_index] = card.model_copy(
            update={
                "variants": variants,
                "exploration_id": exploration.id,
                "launched_at": datetime.now(UTC),
                "launched_by": created_by,
            }
        )
        message.content = content.model_copy(update={"cards": cards}).model_dump(mode="json")
        await explorations.touch(exploration)
        await self.session.flush()
        log.info(
            "chat.card_launched",
            message_id=str(message_id),
            card=card_index,
            generations=[str(g.id) for g in launched],
            usd=str(total),
        )
        return Launched(message=message, generations=launched)
