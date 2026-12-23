"""One-shot Claude actions of the Lab (docs/plan.md 14 and 17.6, revision 2; ticket L1-05).

    structure_profile  a draft's description and imported images -> an EntityProfile
    improve_prompt     a PromptDoc -> a reworded PromptDoc, mentions kept bound, and why
    suggest_tags       outputs (vision) -> tags and detected metadata, stored as suggestions
    voice_brief        an entity -> a voice design description and a sample line
    voice_dialogue     two speakers -> a short exchange, to hear their voices together (L2-07)
    compare_identity   an image against the entity's approved references (vision) -> what
                       matches or differs, aspect by aspect, with no score (ST-17)
    location_directions a place -> directions that really differ (architecture,
                       composition, mood, light), each with its own prompt (ST-20)
    style_directions   an idea -> looks for the whole universe that really differ (line,
                       colour, light, texture), each drawing the same scene (L2-06)
    style_guide        one to three style images (vision) -> the written guide (L2-06)

Each action is prepared (prompt, images, schema, check) without spending, which is what an
estimate prices; then run through `run_structured` (BudgetGuard, scope `lab`, attempts).
The answers are proposals: nothing reaches a profile, a prompt or the canon until a person
applies it. Only suggest_tags writes, and only to the outputs' suggestion fields.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.prompts import PromptLibrary
from studio_core.agents.structured import AgentRun, CheckFailed, estimate_call, run_structured
from studio_core.assets.storage import ObjectStore
from studio_core.config import AssistAction, LLMConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound, ProviderUnavailable
from studio_core.ir.base import EntityRef
from studio_core.ir.lab import EntityProfile, ReferenceAttrs
from studio_core.ir.prompt import MentionSegment, PromptDoc, RefSegment, TextSegment
from studio_core.ir.shot import Framing
from studio_core.lab.drafts import clean_tags
from studio_core.lab.explorations import Mode
from studio_core.lab.style import STYLE_ANCHORS_MAX, style_facts, style_guide
from studio_core.lab.wardrobe import wearer_of
from studio_core.mentions import resolve_prompt
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.elevenlabs import DESCRIPTION, DESIGN_TEXT
from studio_core.providers.llm import LLMCall, LLMClient, LLMImage
from studio_core.settings import AgentModels

DIALOGUE_LINE = (2, 200)  # characters of a line of a test dialogue
SENDABLE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp", "image/gif"})


# ------------------------------------------------------------------ answers (schemas sent)
class _Answer(BaseModel):
    """What the model fills. Closed objects without dicts or bounds, as structured outputs
    take them; the bounds are checked afterwards and sent back when broken."""

    model_config = ConfigDict(extra="forbid")


class Trait(_Answer):
    key: str
    value: str


class ProfileAnswer(_Answer):
    name: str
    names: list[str]
    logline: str
    core: list[Trait]
    surface: list[Trait]
    palette: list[str]
    personality: str
    voice_brief: str
    donts: list[str]
    tags: list[str]
    generation_prompt: str


class PromptAnswer(_Answer):
    text: str
    changes: list[str]


class TagAnswerItem(_Answer):
    index: int
    tags: list[str]
    view_yaw: int | None
    expression: str | None
    pose: str | None
    framing: Framing | None
    lighting: Literal["day", "night", "dusk", "interior", "neutral"] | None


class TagAnswer(_Answer):
    items: list[TagAnswerItem]


class VoiceAnswer(_Answer):
    description: str
    sample_text: str


class DialogueAnswerLine(_Answer):
    speaker: int
    text: str


class DialogueAnswer(_Answer):
    lines: list[DialogueAnswerLine]


IdentityAspect = Literal["face", "silhouette", "hair", "clothes", "style"]
IDENTITY_ASPECTS: tuple[IdentityAspect, ...] = ("face", "silhouette", "hair", "clothes", "style")


class AspectAnswer(_Answer):
    aspect: IdentityAspect
    verdict: Literal["same", "differs", "unclear"]
    note: str


class IdentityAnswer(_Answer):
    aspects: list[AspectAnswer]
    summary: str


DirectionAxis = Literal["architecture", "composition", "mood", "light"]
DIRECTION_PROMPT_CHARS = (60, 600)
DIRECTIONS_MAX = 6
# Two directions whose prompts share more of their words than this are the same picture.
DIRECTION_OVERLAP_MAX = 0.7


class DirectionAnswerItem(_Answer):
    axis: DirectionAxis
    title: str
    pitch: str
    prompt: str


class DirectionsAnswer(_Answer):
    directions: list[DirectionAnswerItem]


StyleAxis = Literal["line", "colour", "light", "texture"]


class StyleDirectionAnswerItem(_Answer):
    axis: StyleAxis
    title: str
    pitch: str
    prompt: str


class StyleDirectionsAnswer(_Answer):
    directions: list[StyleDirectionAnswerItem]


STYLE_GUIDE_CHARS = (120, 1500)


class StyleGuideAnswer(_Answer):
    guide: str


class RankedImage(_Answer):
    index: int
    reason: str


class RankingAnswer(_Answer):
    ranking: list[RankedImage]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.casefold()) if len(w) > 2}


def prompt_overlap(a: str, b: str) -> float:
    """Share of common words (Jaccard) of two prompts: 1 is the same text."""
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa | wb else 1.0


# ------------------------------------------------------------------ results
@dataclass(frozen=True)
class ProfileProposal:
    profile: EntityProfile
    names: list[str]  # other possible names
    base_revision: int | None  # the revision it was made from (None: no profile yet)


@dataclass(frozen=True)
class ImprovedPrompt:
    prompt_doc: PromptDoc
    changes: list[str]


@dataclass(frozen=True)
class SuggestedTags:
    output_id: UUID
    tags: list[str]
    attrs: ReferenceAttrs


@dataclass(frozen=True)
class VoiceBrief:
    description: str
    sample_text: str


@dataclass(frozen=True)
class LocationDirection:
    axis: DirectionAxis
    title: str  # in the creator's language
    pitch: str  # in the creator's language
    prompt: str  # English, for the image model


@dataclass(frozen=True)
class StyleDirection:
    axis: StyleAxis
    title: str  # in the creator's language
    pitch: str  # in the creator's language
    prompt: str  # English, for the image model


def _check_directions(
    items: Sequence[DirectionAnswerItem | StyleDirectionAnswerItem], count: int
) -> None:
    """The directions asked for, each on its own axis and really another picture."""
    errors: list[str] = []
    if len(items) != count:
        errors.append(f"directions: {len(items)} given, {count} asked")
    if len({d.axis for d in items}) < min(len(items), 4):
        errors.append("directions: each must change a different axis")
    for i, d in enumerate(items, start=1):
        errors += _within(f"directions[{i}].prompt", d.prompt, DIRECTION_PROMPT_CHARS)
        if not d.title.strip() or not d.pitch.strip():
            errors.append(f"directions[{i}]: a title and a pitch are needed")
    for i, a in enumerate(items, start=1):
        for j, b in enumerate(items[i:], start=i + 1):
            if prompt_overlap(a.prompt, b.prompt) > DIRECTION_OVERLAP_MAX:
                errors.append(
                    f"directions {i} and {j} are the same picture: change more than a word"
                )
    if errors:
        raise CheckFailed(errors)


@dataclass(frozen=True)
class RankedConcept:
    output_id: UUID
    reason: str


@dataclass(frozen=True)
class IdentityComparison:
    """What Claude sees, aspect by aspect: a description for a person to weigh, never a
    score (ST-17)."""

    asset_id: UUID
    references: list[UUID]  # the approved references' assets sent before it, in order
    aspects: list[AspectAnswer]  # in IDENTITY_ASPECTS order
    summary: str


@dataclass(frozen=True)
class Prepared[T: BaseModel, U]:
    """A call ready to price or run."""

    action: AssistAction
    call: LLMCall
    schema: type[T]
    check: Callable[[T], U]
    what: str


@dataclass(frozen=True)
class AssistEstimate:
    usd: Decimal  # what one attempt reserves
    max_usd: Decimal  # if every attempt were needed
    model: str


# ------------------------------------------------------------------ prompt markers
_MARKER = re.compile(r"\[\[([^\[\]]*)\]\]")


def marked_text(doc: PromptDoc) -> str:
    """A prompt as the model edits it: mentions as [[slug]], dropped images as [[ref:N]]."""
    refs = {a: n for n, a in enumerate(doc.ref_asset_ids(), start=1)}
    parts: list[str] = []
    for segment in doc.segments:
        match segment:
            case TextSegment(text=text):
                parts.append(text.replace("[[", "[ [").replace("]]", "] ]"))
            case MentionSegment(entity=entity):
                parts.append(f"[[{entity.slug}]]")
            case RefSegment(asset_id=asset_id):
                parts.append(f"[[ref:{refs[asset_id]}]]")
    return "".join(parts)


def parse_marked(
    text: str, *, mentions: dict[str, MentionSegment], refs: Sequence[UUID], language: str
) -> PromptDoc:
    """The model's text back into a PromptDoc; an unknown marker fails the check."""
    segments: list[TextSegment | MentionSegment | RefSegment] = []
    errors: list[str] = []
    cursor = 0
    for match in _MARKER.finditer(text):
        if match.start() > cursor:
            segments.append(TextSegment(text=text[cursor : match.start()]))
        cursor = match.end()
        token = match.group(1).strip()
        if token.startswith("ref:"):
            number = token[4:]
            if number.isdigit() and 1 <= int(number) <= len(refs):
                segments.append(RefSegment(asset_id=refs[int(number) - 1]))
            else:
                errors.append(f"text: [[{token}]] is not one of the original images")
        elif token in mentions:
            segments.append(mentions[token])
        else:
            known = ", ".join(f"[[{s}]]" for s in mentions) or "none"
            errors.append(f"text: [[{token}]] is not a mention of the prompt (known: {known})")
    if cursor < len(text):
        segments.append(TextSegment(text=text[cursor:]))
    if errors:
        raise CheckFailed(errors)
    if not any(not isinstance(s, TextSegment) or s.text.strip() for s in segments):
        raise CheckFailed(["text: the improved prompt is empty"])
    return PromptDoc(segments=segments, language=language)


def _within(field: str, value: str, bounds: tuple[int, int]) -> list[str]:
    n = len(value.strip())
    if bounds[0] <= n <= bounds[1]:
        return []
    return [f"{field}: {n} characters, must be {bounds[0]} to {bounds[1]}"]


# ------------------------------------------------------------------ service
class AssistService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        llm: LLMClient | None,
        budget: BudgetGuard,
        config: LLMConfig,
        models_: AgentModels,
        prompts: PromptLibrary,
        store: ObjectStore,
    ) -> None:
        self.session = session
        self.llm = llm
        self.budget = budget
        self.config = config
        self.models = models_
        self.prompts = prompts
        self.store = store

    # -------------------------------------------------------------- shared
    def _call(
        self,
        action: AssistAction,
        *,
        system: str,
        prompt: str,
        images: Sequence[LLMImage] = (),
        metadata: dict[str, Any],
    ) -> LLMCall:
        settings = self.config.assist.actions[action]
        return LLMCall(
            purpose=f"assist.{action}",
            model=self.models.for_agent(settings.agent),
            system=system,
            prompt=prompt,
            max_tokens=settings.max_tokens,
            effort=settings.effort,
            images=tuple(images),
            metadata={
                "trace_id": str(uuid.uuid4()),
                "trace_name": f"assist.{action}",
                **{k: str(v) for k, v in metadata.items() if v is not None},
            },
        )

    def estimate(self, prepared: Prepared[Any, Any]) -> AssistEstimate:
        usd = estimate_call(prepared.call, self.config, prepared.schema)
        return AssistEstimate(
            usd=usd, max_usd=usd * self.config.assist.max_attempts, model=prepared.call.model
        )

    async def run[T: BaseModel, U](
        self, prepared: Prepared[T, U], *, autopilot_run_id: UUID | None = None
    ) -> AgentRun[U]:
        if self.llm is None:
            raise ProviderUnavailable(
                "Claude is not configured here (ANTHROPIC_API_KEY is not set)", retryable=False
            )
        return await run_structured(
            self.llm,
            self.budget,
            self.config,
            prepared.call,
            prepared.schema,
            check=prepared.check,
            what=prepared.what,
            max_attempts=self.config.assist.max_attempts,
            scope="lab",
            autopilot_run_id=autopilot_run_id,
        )

    async def universe(self, universe_id: UUID) -> models.Universe:
        return await self._universe(universe_id)

    async def art_director(self, universe: models.Universe, mode: Mode) -> str:
        """The art director's system prompt for a universe and a mode."""
        return await self._art_director(universe, mode)

    async def images(self, asset_ids: Sequence[UUID]) -> list[LLMImage]:
        """Images as Claude receives them (thumbnails when they have one)."""
        return await self._images(asset_ids)

    async def _universe(self, universe_id: UUID) -> models.Universe:
        universe = await self.session.get(models.Universe, universe_id)
        if universe is None:
            raise NotFound(f"universe {universe_id} not found")
        return universe

    async def _entity(self, entity_id: UUID) -> models.Entity:
        entity = await self.session.get(models.Entity, entity_id)
        if entity is None:
            raise NotFound(f"entity {entity_id} not found")
        return entity

    async def _art_director(self, universe: models.Universe, mode: Mode) -> str:
        return self.prompts.render(
            "art_director.md",
            universe={
                "name": universe.name,
                "style": style_facts(universe.style),
                "bible": universe.bible_md[: self.config.assist.bible_chars].strip(),
            },
            mode=mode,
            language_name=self.config.assist.creator_language,
        )

    async def _images(self, asset_ids: Sequence[UUID]) -> list[LLMImage]:
        """Images as sent: each one's thumbnail when it has one (smaller), else itself."""
        ids = list(dict.fromkeys(asset_ids))
        if len(ids) > self.config.assist.max_images:
            raise InvalidInput(
                f"{len(ids)} images: at most {self.config.assist.max_images} per call",
                field="asset_ids",
            )
        rows = {
            a.id: a
            for a in await self.session.scalars(
                select(models.Asset).where(models.Asset.id.in_(ids))
            )
        }
        images = []
        for n, asset_id in enumerate(ids, start=1):
            asset = rows.get(asset_id)
            if asset is None:
                raise NotFound(f"asset {asset_id} not found")
            if asset.kind != "image":
                raise InvalidInput(f"asset {asset_id} is a {asset.kind}, not an image")
            sent = asset
            thumbnail_id = asset.meta.get("thumbnail_asset_id")
            if thumbnail_id:
                thumbnail = await self.session.get(models.Asset, UUID(str(thumbnail_id)))
                if thumbnail is not None:
                    sent = thumbnail
            if sent.mime not in SENDABLE_MIMES:
                raise InvalidInput(f"asset {asset_id}: {sent.mime} cannot be sent to Claude")
            data = await self.store.get_bytes(sent.storage_key)
            images.append(LLMImage(media_type=sent.mime, data=data, label=f"image {n} {asset_id}"))
        return images

    # -------------------------------------------------------------- structure_profile
    async def prepare_structure_profile(
        self,
        entity_id: UUID,
        *,
        description: PromptDoc,
        asset_ids: Sequence[UUID] = (),
        mode: Mode = "copilot",
    ) -> Prepared[ProfileAnswer, ProfileProposal]:
        entity = await self._entity(entity_id)
        if entity.lifecycle != "draft":
            raise InvalidStateTransition(
                f"{entity.name} is {entity.lifecycle}: only a draft's profile is structured",
                lifecycle=entity.lifecycle,
            )
        universe = await self._universe(entity.universe_id)
        resolved = await resolve_prompt(self.session, universe.id, description)
        images = await self._images([*asset_ids, *resolved.prompt.ref_asset_ids()])
        current = await self.session.scalar(
            select(models.EntityProfile)
            .where(models.EntityProfile.entity_id == entity.id)
            .order_by(models.EntityProfile.revision.desc())
            .limit(1)
        )
        prompt = self.prompts.render(
            "assist/structure_profile.md",
            kind=entity.kind,
            kind_label=entity.kind,
            current=None
            if current is None
            else {
                "revision": current.revision,
                "json": EntityProfile.model_validate(current.profile).model_dump_json(
                    exclude_defaults=True
                ),
            },
            description=resolved.prompt.plain_text().strip(),
            images=len(images),
        )
        max_tags = self.config.assist.max_tags
        kind = entity.kind
        # An outfit made for someone is drawn on them (L2-02): the prompt starts with them.
        wearer = await wearer_of(self.session, entity)
        worn_by: list[MentionSegment | TextSegment] = []
        if wearer is not None and wearer.slug:
            ref = EntityRef(entity_id=wearer.id, slug=wearer.slug)
            worn_by = [MentionSegment(entity=ref, label=wearer.name), TextSegment(text=" wearing ")]

        def check(answer: ProfileAnswer) -> ProfileProposal:
            if not answer.generation_prompt.strip():
                raise CheckFailed(["generation_prompt: must not be empty"])
            profile = EntityProfile.model_validate(
                {
                    "kind": kind,
                    "name": answer.name.strip(),
                    "logline": answer.logline.strip(),
                    "core": {t.key.strip(): t.value.strip() for t in answer.core if t.key.strip()},
                    "surface": {
                        t.key.strip(): t.value.strip() for t in answer.surface if t.key.strip()
                    },
                    "palette": [c.strip() for c in answer.palette],
                    "personality": answer.personality.strip(),
                    "voice_brief": answer.voice_brief.strip(),
                    "donts": [d.strip() for d in answer.donts if d.strip()],
                    "tags": clean_tags(answer.tags)[:max_tags],
                    "generation_prompt": PromptDoc(
                        segments=[*worn_by, TextSegment(text=answer.generation_prompt.strip())]
                    ),
                }
            )
            names = [n.strip() for n in answer.names if n.strip() and n.strip() != profile.name]
            return ProfileProposal(
                profile=profile,
                names=list(dict.fromkeys(names))[:3],
                base_revision=None if current is None else current.revision,
            )

        return Prepared(
            action="structure_profile",
            call=self._call(
                "structure_profile",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                images=images,
                metadata={"universe_id": universe.id, "entity_id": entity.id},
            ),
            schema=ProfileAnswer,
            check=check,
            what="a valid profile",
        )

    # -------------------------------------------------------------- improve_prompt
    async def prepare_improve_prompt(
        self,
        universe_id: UUID,
        prompt_doc: PromptDoc,
        *,
        goal: str = "",
        media: Literal["image", "video"] = "image",
        model: str | None = None,
        mode: Mode = "copilot",
    ) -> Prepared[PromptAnswer, ImprovedPrompt]:
        universe = await self._universe(universe_id)
        resolved = await resolve_prompt(self.session, universe.id, prompt_doc)
        doc = resolved.prompt
        if not doc.segments:
            raise InvalidInput("an empty prompt cannot be improved", field="prompt_doc")
        entities = {
            e.id: e
            for e in await self.session.scalars(
                select(models.Entity).where(
                    models.Entity.id.in_([r.entity_id for r in doc.mentioned()])
                )
            )
        }
        mentions: dict[str, MentionSegment] = {}
        for segment in doc.segments:
            if isinstance(segment, MentionSegment):
                mentions.setdefault(segment.entity.slug, segment)
        prompt = self.prompts.render(
            "assist/improve_prompt.md",
            goal=goal.strip(),
            media=media,
            model=model,
            mentions=[
                {
                    "slug": s.entity.slug,
                    "name": s.label,
                    "kind": entities[s.entity.entity_id].kind,
                    "description": entities[s.entity.entity_id].description_short,
                }
                for s in mentions.values()
            ],
            text=marked_text(doc),
            language_name=self.config.assist.creator_language,
        )
        refs = doc.ref_asset_ids()

        def check(answer: PromptAnswer) -> ImprovedPrompt:
            improved = parse_marked(
                answer.text.strip(), mentions=mentions, refs=refs, language=doc.language
            )
            return ImprovedPrompt(
                prompt_doc=improved, changes=[c.strip() for c in answer.changes if c.strip()]
            )

        return Prepared(
            action="improve_prompt",
            call=self._call(
                "improve_prompt",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                metadata={"universe_id": universe.id},
            ),
            schema=PromptAnswer,
            check=check,
            what="a usable prompt",
        )

    # -------------------------------------------------------------- suggest_tags
    async def _outputs(self, output_ids: Sequence[UUID]) -> list[models.GenerationOutput]:
        ids = list(dict.fromkeys(output_ids))
        if not ids:
            raise InvalidInput("no output to tag", field="output_ids")
        rows = {
            o.id: o
            for o in await self.session.scalars(
                select(models.GenerationOutput).where(models.GenerationOutput.id.in_(ids))
            )
        }
        missing = [str(i) for i in ids if i not in rows]
        if missing:
            raise NotFound(f"outputs not found: {', '.join(missing)}")
        return [rows[i] for i in ids]

    async def prepare_suggest_tags(
        self, output_ids: Sequence[UUID]
    ) -> Prepared[TagAnswer, list[SuggestedTags]]:
        outputs = await self._outputs(output_ids)
        if len(outputs) > self.config.assist.max_images:
            raise InvalidInput(
                f"{len(outputs)} outputs: at most {self.config.assist.max_images} per call",
                field="output_ids",
            )
        generation = await self.session.get(models.Generation, outputs[0].generation_id)
        images = await self._images([o.asset_id for o in outputs])
        max_tags = self.config.assist.max_tags
        items = [
            {
                "index": n,
                "expected": ", ".join(
                    f"{k} {v}" for k, v in sorted(o.attrs.items()) if k != "detected" and v
                ),
                "tags": list(o.tags),
            }
            for n, o in enumerate(outputs, start=1)
        ]
        prompt = self.prompts.render(
            "assist/suggest_tags.md", count=len(outputs), items=items, max_tags=max_tags
        )

        def check(answer: TagAnswer) -> list[SuggestedTags]:
            indexes = sorted(i.index for i in answer.items)
            if indexes != list(range(1, len(outputs) + 1)):
                raise CheckFailed(
                    [f"items: give exactly one item per image, indexes 1 to {len(outputs)}"]
                )
            by_index = {i.index: i for i in answer.items}
            result = []
            for n, output in enumerate(outputs, start=1):
                item = by_index[n]
                own = {t.casefold() for t in output.tags}
                tags = [t for t in clean_tags(item.tags) if t.casefold() not in own][:max_tags]
                attrs = ReferenceAttrs.model_validate(
                    {
                        "view_yaw": item.view_yaw,
                        "expression": item.expression,
                        "pose": item.pose,
                        "framing": item.framing,
                        "lighting": item.lighting,
                    }
                )
                result.append(SuggestedTags(output_id=output.id, tags=tags, attrs=attrs))
            return result

        return Prepared(
            action="suggest_tags",
            call=self._call(
                "suggest_tags",
                system=self.prompts.render(
                    "archivist.md", language_name=self.config.assist.creator_language
                ),
                prompt=prompt,
                images=images,
                metadata={
                    "universe_id": generation.universe_id if generation else None,
                    "generation_id": outputs[0].generation_id,
                },
            ),
            schema=TagAnswer,
            check=check,
            what="tags for every image",
        )

    # -------------------------------------------------------------- rank_concepts (L2-09)
    def estimate_ranking(self, count: int) -> Decimal:
        """What ranking `count` images would reserve, before they exist."""
        blank = LLMImage(media_type="image/png", data=b"")
        call = self._call(
            "rank_concepts", system="", prompt="", images=[blank] * count, metadata={}
        )
        return estimate_call(call, self.config, RankingAnswer)

    async def prepare_rank_concepts(
        self, entity_id: UUID, output_ids: Sequence[UUID], *, mode: Mode = "autopilot"
    ) -> Prepared[RankingAnswer, list[RankedConcept]]:
        """The concepts of an entity, best first, judged on its profile."""
        entity = await self._entity(entity_id)
        universe = await self._universe(entity.universe_id)
        outputs = await self._outputs(output_ids)
        images = await self._images([o.asset_id for o in outputs])
        stored = await self.session.scalar(
            select(models.EntityProfile.profile)
            .where(models.EntityProfile.entity_id == entity.id)
            .order_by(models.EntityProfile.revision.desc())
            .limit(1)
        )
        profile = EntityProfile.model_validate(stored) if stored else None
        prompt = self.prompts.render(
            "assist/rank_concepts.md",
            count=len(outputs),
            name=entity.name,
            kind_label=entity.kind,
            logline=profile.logline if profile else "",
            traits=[*profile.core.items(), *profile.surface.items()] if profile else [],
            palette=profile.palette if profile else [],
            donts=profile.donts if profile else [],
            description=entity.description_short or entity.name,
            language_name=self.config.assist.creator_language,
        )

        def check(answer: RankingAnswer) -> list[RankedConcept]:
            indexes = [r.index for r in answer.ranking]
            if sorted(indexes) != list(range(1, len(outputs) + 1)):
                raise CheckFailed(
                    [f"ranking: give each image exactly once, indexes 1 to {len(outputs)}"]
                )
            if any(not r.reason.strip() for r in answer.ranking):
                raise CheckFailed(["ranking.reason: must not be empty"])
            return [
                RankedConcept(output_id=outputs[r.index - 1].id, reason=r.reason.strip())
                for r in answer.ranking
            ]

        return Prepared(
            action="rank_concepts",
            call=self._call(
                "rank_concepts",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                images=images,
                metadata={"universe_id": universe.id, "entity_id": entity.id},
            ),
            schema=RankingAnswer,
            check=check,
            what="a ranking of every image",
        )

    async def store_suggestions(self, suggestions: Sequence[SuggestedTags]) -> None:
        """Suggested tags replace the previous suggestion; detected metadata goes to
        `attrs.detected`, next to what the preset knew."""
        outputs = {o.id: o for o in await self._outputs([s.output_id for s in suggestions])}
        for suggestion in suggestions:
            output = outputs[suggestion.output_id]
            output.suggested_tags = suggestion.tags
            output.attrs = {
                **output.attrs,
                "detected": suggestion.attrs.model_dump(
                    mode="json", exclude_none=True, exclude={"ir_version"}
                ),
            }
        await self.session.flush()

    # -------------------------------------------------------------- voice_brief
    async def prepare_voice_brief(
        self, entity_id: UUID, *, notes: str = "", mode: Mode = "copilot"
    ) -> Prepared[VoiceAnswer, VoiceBrief]:
        entity = await self._entity(entity_id)
        universe = await self._universe(entity.universe_id)
        current = await self.session.scalar(
            select(models.EntityProfile)
            .where(models.EntityProfile.entity_id == entity.id)
            .order_by(models.EntityProfile.revision.desc())
            .limit(1)
        )
        profile = (
            EntityProfile.model_validate(current.profile).model_dump_json(
                exclude_defaults=True, exclude={"generation_prompt"}
            )
            if current is not None
            else entity.description_short
        )
        prompt = self.prompts.render(
            "assist/voice_brief.md",
            name=entity.name,
            kind_label=entity.kind,
            profile=profile,
            notes=notes.strip(),
            description_chars=DESCRIPTION,
            sample_chars=DESIGN_TEXT,
            language_name=self.config.assist.creator_language,
        )

        def check(answer: VoiceAnswer) -> VoiceBrief:
            errors = _within("description", answer.description, DESCRIPTION) + _within(
                "sample_text", answer.sample_text, DESIGN_TEXT
            )
            if errors:
                raise CheckFailed(errors)
            return VoiceBrief(
                description=answer.description.strip(), sample_text=answer.sample_text.strip()
            )

        return Prepared(
            action="voice_brief",
            call=self._call(
                "voice_brief",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                metadata={"universe_id": universe.id, "entity_id": entity.id},
            ),
            schema=VoiceAnswer,
            check=check,
            what="a voice brief within the voice design limits",
        )

    # -------------------------------------------------------------- voice_dialogue
    async def prepare_voice_dialogue(
        self,
        universe_id: UUID,
        speakers: Sequence[tuple[str, UUID | None]],
        *,
        count: int = 4,
        notes: str = "",
        mode: Mode = "copilot",
    ) -> Prepared[DialogueAnswer, list[tuple[int, str]]]:
        """Lines for two voices heard together; a speaker is a character of the universe, or a
        voice alone. The answer gives each line's speaker by rank (0 or 1)."""
        universe = await self._universe(universe_id)
        who = []
        for name, entity_id in speakers:
            profile = ""
            if entity_id is not None:
                entity = await self._entity(entity_id)
                if entity.universe_id != universe.id:
                    raise NotFound(f"entity {entity_id} does not exist in this universe")
                current = await self.session.scalar(
                    select(models.EntityProfile)
                    .where(models.EntityProfile.entity_id == entity.id)
                    .order_by(models.EntityProfile.revision.desc())
                    .limit(1)
                )
                profile = (
                    EntityProfile.model_validate(current.profile).model_dump_json(
                        exclude_defaults=True, exclude={"generation_prompt"}
                    )
                    if current is not None
                    else entity.description_short
                )
            who.append({"name": name, "profile": profile})
        prompt = self.prompts.render(
            "assist/voice_dialogue.md",
            speakers=who,
            count=count,
            notes=notes.strip(),
            line_chars=DIALOGUE_LINE,
            language_name=self.config.assist.creator_language,
        )

        def check(answer: DialogueAnswer) -> list[tuple[int, str]]:
            errors = []
            if len(answer.lines) != count:
                errors.append(f"lines: {len(answer.lines)} lines, must be {count}")
            if {line.speaker for line in answer.lines} != {1, 2}:
                errors.append("speaker: 1 or 2, and both must speak")
            for n, line in enumerate(answer.lines, start=1):
                errors += _within(f"lines[{n}].text", line.text, DIALOGUE_LINE)
            if errors:
                raise CheckFailed(errors)
            return [(line.speaker - 1, line.text.strip()) for line in answer.lines]

        return Prepared(
            action="voice_dialogue",
            call=self._call(
                "voice_dialogue",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                metadata={"universe_id": universe.id},
            ),
            schema=DialogueAnswer,
            check=check,
            what="a dialogue between the two speakers",
        )

    # -------------------------------------------------------------- location_directions
    async def prepare_location_directions(
        self, entity_id: UUID, *, count: int = 4, notes: str = "", mode: Mode = "copilot"
    ) -> Prepared[DirectionsAnswer, list[LocationDirection]]:
        """Directions for a place that really differ, before its concepts (ST-20): each
        changes a different axis and has its own prompt, so one generation per direction
        gives pictures that do not look alike."""
        entity = await self._entity(entity_id)
        if entity.kind != "location":
            raise InvalidInput("directions are for a place", field="entity_id")
        if not 2 <= count <= DIRECTIONS_MAX:
            raise InvalidInput(f"between 2 and {DIRECTIONS_MAX} directions", field="count")
        universe = await self._universe(entity.universe_id)
        current = await self.session.scalar(
            select(models.EntityProfile)
            .where(models.EntityProfile.entity_id == entity.id)
            .order_by(models.EntityProfile.revision.desc())
            .limit(1)
        )
        profile = (
            EntityProfile.model_validate(current.profile).model_dump_json(
                exclude_defaults=True, exclude={"generation_prompt"}
            )
            if current is not None
            else entity.description_short
        )
        prompt = self.prompts.render(
            "assist/location_directions.md",
            name=entity.name,
            count=count,
            profile=profile,
            notes=notes.strip(),
            prompt_chars=DIRECTION_PROMPT_CHARS,
            language_name=self.config.assist.creator_language,
        )

        def check(answer: DirectionsAnswer) -> list[LocationDirection]:
            items = answer.directions
            _check_directions(items, count)
            return [
                LocationDirection(
                    axis=d.axis,
                    title=d.title.strip(),
                    pitch=d.pitch.strip(),
                    prompt=" ".join(d.prompt.split()),
                )
                for d in items
            ]

        return Prepared(
            action="location_directions",
            call=self._call(
                "location_directions",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                metadata={"universe_id": universe.id, "entity_id": entity.id},
            ),
            schema=DirectionsAnswer,
            check=check,
            what=f"{count} directions that each change a different axis",
        )

    # -------------------------------------------------------------- style (L2-06)
    async def prepare_style_directions(
        self, universe_id: UUID, *, idea: str = "", count: int = 4, mode: Mode = "copilot"
    ) -> Prepared[StyleDirectionsAnswer, list[StyleDirection]]:
        """Looks for a whole universe: the same scene drawn each time in another style, so
        that a person compares styles and nothing else."""
        if not 2 <= count <= DIRECTIONS_MAX:
            raise InvalidInput(f"between 2 and {DIRECTIONS_MAX} directions", field="count")
        universe = await self._universe(universe_id)
        prompt = self.prompts.render(
            "assist/style_directions.md",
            name=universe.name,
            count=count,
            idea=idea.strip(),
            prompt_chars=DIRECTION_PROMPT_CHARS,
            language_name=self.config.assist.creator_language,
        )

        def check(answer: StyleDirectionsAnswer) -> list[StyleDirection]:
            _check_directions(answer.directions, count)
            return [
                StyleDirection(
                    axis=d.axis,
                    title=d.title.strip(),
                    pitch=d.pitch.strip(),
                    prompt=" ".join(d.prompt.split()),
                )
                for d in answer.directions
            ]

        return Prepared(
            action="style_directions",
            call=self._call(
                "style_directions",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                metadata={"universe_id": universe.id},
            ),
            schema=StyleDirectionsAnswer,
            check=check,
            what=f"{count} looks that each change a different axis",
        )

    async def prepare_style_guide(
        self, universe_id: UUID, asset_ids: Sequence[UUID], *, mode: Mode = "copilot"
    ) -> Prepared[StyleGuideAnswer, str]:
        """The written guide of the images a person is about to adopt: what to repeat in
        every image of the universe. A proposal, edited then adopted by hand."""
        if not 1 <= len(asset_ids) <= STYLE_ANCHORS_MAX:
            raise InvalidInput(f"between 1 and {STYLE_ANCHORS_MAX} images", field="asset_ids")
        universe = await self._universe(universe_id)
        images = await self._images(asset_ids)
        prompt = self.prompts.render(
            "assist/style_guide.md",
            name=universe.name,
            images=len(images),
            current=style_guide(universe.style),
            guide_chars=STYLE_GUIDE_CHARS,
            language_name=self.config.assist.creator_language,
        )

        def check(answer: StyleGuideAnswer) -> str:
            guide = answer.guide.strip()
            if errors := _within("guide", guide, STYLE_GUIDE_CHARS):
                raise CheckFailed(errors)
            return guide

        return Prepared(
            action="style_guide",
            call=self._call(
                "style_guide",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                images=images,
                metadata={"universe_id": universe.id},
            ),
            schema=StyleGuideAnswer,
            check=check,
            what="a style guide within the length asked",
        )

    # -------------------------------------------------------------- compare_identity
    async def official_references(
        self, entity_id: UUID, *, excluding: UUID | None = None
    ) -> list[tuple[models.CapsuleItem, models.Asset]]:
        """The approved image references of an entity, anchors first, as many as one call
        sends with the image to compare."""
        rows = await self.session.execute(
            select(models.CapsuleItem, models.Asset)
            .join(models.Asset, models.Asset.id == models.CapsuleItem.asset_id)
            .where(
                models.CapsuleItem.entity_id == entity_id,
                models.CapsuleItem.status == "approved",
                models.Asset.kind == "image",
            )
            .order_by(models.CapsuleItem.is_anchor.desc(), models.CapsuleItem.created_at)
        )
        found = [(i, a) for i, a in rows.all() if a.id != excluding]
        return found[: max(0, self.config.assist.max_images - 1)]

    async def prepare_compare_identity(
        self, entity_id: UUID, asset_id: UUID, *, mode: Mode = "copilot"
    ) -> Prepared[IdentityAnswer, IdentityComparison]:
        entity = await self._entity(entity_id)
        universe = await self._universe(entity.universe_id)
        references = await self.official_references(entity.id, excluding=asset_id)
        if not references:
            raise InvalidInput(
                f"Aucune autre image validée de {entity.name} : rien à quoi comparer celle-ci",
                field="entity_id",
            )
        images = await self._images([*(a.id for _, a in references), asset_id])
        prompt = self.prompts.render(
            "assist/compare_identity.md",
            name=entity.name,
            kind_label=entity.kind,
            description=entity.description_short,
            count=len(references),
            labels=[_reference_words(i) for i, _ in references],
            language_name=self.config.assist.creator_language,
        )
        sent = [a.id for _, a in references]

        def check(answer: IdentityAnswer) -> IdentityComparison:
            errors = []
            given = [a.aspect for a in answer.aspects]
            if sorted(given) != sorted(IDENTITY_ASPECTS):
                errors.append(
                    "aspects: give exactly one entry for each of " + ", ".join(IDENTITY_ASPECTS)
                )
            errors += [
                f"aspects.{a.aspect}.note: must not be empty"
                for a in answer.aspects
                if not a.note.strip()
            ]
            if not answer.summary.strip():
                errors.append("summary: must not be empty")
            if errors:
                raise CheckFailed(errors)
            by_aspect = {a.aspect: a for a in answer.aspects}
            return IdentityComparison(
                asset_id=asset_id,
                references=sent,
                aspects=[
                    AspectAnswer(
                        aspect=k, verdict=by_aspect[k].verdict, note=by_aspect[k].note.strip()
                    )
                    for k in IDENTITY_ASPECTS
                ],
                summary=answer.summary.strip(),
            )

        return Prepared(
            action="compare_identity",
            call=self._call(
                "compare_identity",
                system=await self._art_director(universe, mode),
                prompt=prompt,
                images=images,
                metadata={"universe_id": universe.id, "entity_id": entity.id},
            ),
            schema=IdentityAnswer,
            check=check,
            what="one finding per aspect",
        )


def _reference_words(item: models.CapsuleItem) -> str:
    """A reference as the prompt names it: "anchor", "view, yaw 90", "expression, joy"."""
    words = ["anchor" if item.is_anchor else item.role]
    attrs = item.attrs or {}
    if item.view_yaw is not None:
        words.append(f"yaw {item.view_yaw}")
    if attrs.get("expression"):
        words.append(str(attrs["expression"]))
    return ", ".join(words)
