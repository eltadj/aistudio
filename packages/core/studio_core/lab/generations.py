"""Generations of the Lab: priced, launched, listed (docs/plan.md, sections 7, 12 and 16).

A generation is one provider call. Before launch, its spec is checked and built into the
exact request (`build` is pure), which gives the estimate shown on the button and the amount
reserved later; a launch above `ui.confirm_above_usd` must confirm at least that estimate.
LabGenerationWorkflow does the rest (`studio_core.lab.runner`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound, ProviderError
from studio_core.ir.lab import GenerationSpec, ReferenceAttrs, Region
from studio_core.ir.prompt import PromptDoc
from studio_core.lab.backends import Backend, BackendPool
from studio_core.lab.delivery import Delivery, delivery
from studio_core.lab.drafts import clean_tags
from studio_core.lab.references import rescope
from studio_core.lab.resolve import as_sent, resolve_references
from studio_core.providers.base import (
    ModelCapabilities,
    ProviderRequest,
    ResolvedReferences,
    billed_seconds,
    region_fallback,
)
from studio_core.providers.pricing import Rate

UNITS = {"second": "seconds", "image": "images", "1k_chars": "characters"}
VIDEO_SECONDS = "video_seconds"  # sent and produced, of a model that bills both (ADR 0017)
FINISHED = ("completed", "failed", "cancelled", "budget_blocked")
OutputState = Literal["new", "kept", "rejected"]
UNSET: Any = object()


DETECTED = "detected"
FROM_TAKE = "from_take"  # the shot, the take and the second an image was read in (M8-05)


def split_attrs(attrs: dict[str, Any]) -> tuple[ReferenceAttrs, ReferenceAttrs | None]:
    """`generation_outputs.attrs`: what is known (preset, person) and, under `detected`, what
    the archivist saw. A reference read in a clip also says which one (`FROM_TAKE`)."""
    known = {k: v for k, v in attrs.items() if k not in (DETECTED, FROM_TAKE)}
    detected = attrs.get(DETECTED)
    return ReferenceAttrs.model_validate(known), (
        ReferenceAttrs.model_validate(detected) if detected else None
    )


def merge_attrs(attrs: dict[str, Any], change: ReferenceAttrs) -> dict[str, Any]:
    """The known attrs with the fields `change` was given (a null clears one); what was
    detected and the take of origin are kept as they are."""
    known, _ = split_attrs(attrs)
    given = change.model_fields_set - {"ir_version"}
    merged = {
        **known.model_dump(mode="json", exclude_none=True, exclude={"ir_version"}),
        **change.model_dump(mode="json", include=given),
    }
    clean = {k: v for k, v in merged.items() if v is not None}
    ReferenceAttrs.model_validate(clean)
    return {**clean, **{k: attrs[k] for k in (DETECTED, FROM_TAKE) if attrs.get(k)}}


def billing_units(
    caps: ModelCapabilities, spec: GenerationSpec, refs: ResolvedReferences
) -> tuple[Decimal, str]:
    """What the call is billed on, for the reservation: seconds, images or characters."""
    match caps.cost.unit:
        case "second":
            seconds, with_video = billed_seconds(caps, spec, refs)
            return Decimal(str(seconds)), VIDEO_SECONDS if with_video else UNITS["second"]
        case "image":
            return Decimal(spec.n_outputs), UNITS["image"]
        case _:
            # A design is billed on the line its previews say, once each.
            line = spec.params.get("text") if spec.operator == "voice_design" else None
            said = line if isinstance(line, str) else spec.prompt or spec.instruction
            return Decimal(len(said) * spec.n_outputs), UNITS["1k_chars"]


def build_request(
    backend: Backend, spec: GenerationSpec, refs: ResolvedReferences
) -> ProviderRequest:
    """`backend.build`, with a spec the model refuses reported as invalid input (422)."""
    try:
        return backend.build(spec, refs)
    except ProviderError as exc:
        if exc.extra.get("provider_code") == "invalid":
            raise InvalidInput(exc.detail, field="spec_draft") from exc
        raise


def stored_request(generation: models.Generation, usd: Decimal | float) -> ProviderRequest:
    """The request written before submission, as a ProviderRequest (its hash is checked)."""
    if generation.request is None or generation.request_hash is None:
        raise InvalidStateTransition(f"generation {generation.id} has no request yet")
    request = ProviderRequest.of(generation.backend_id, generation.request, float(usd))
    if request.request_hash != generation.request_hash:
        raise InvalidStateTransition(
            f"generation {generation.id}: stored request does not match its request_hash"
        )
    return request


@dataclass(frozen=True)
class Priced:
    """A spec built into its request: the estimate, and what the reservation will count."""

    spec: GenerationSpec
    caps: ModelCapabilities
    request: ProviderRequest
    units: Decimal
    unit: str
    rate: Rate | None = None  # where the price comes from (config/pricing.yaml); none: a fake
    price_unit: str | None = None  # what the provider bills: second, image, 1k_chars, token
    refs: ResolvedReferences | None = None  # with their URLs: where each goes (ST-16)
    # The zone a person drew, also when the model takes it as words in `instruction` (L2-03).
    region: Region | None = None

    def delivery(self) -> Delivery | None:
        return None if self.refs is None else delivery(self.request, self.refs)

    @property
    def usd(self) -> Decimal:
        return Decimal(str(self.request.estimated_cost_usd))

    @property
    def usd_per_unit(self) -> float:
        if self.rate is not None and self.rate.video is not None and self.units:
            return round(self.request.estimated_cost_usd / float(self.units), 4)  # of this one
        with_video = self.caps.cost_usd_per_s_with_video
        if self.unit == VIDEO_SECONDS and with_video is not None:
            return with_video
        return self.caps.cost.usd_per_unit


@dataclass(frozen=True)
class FeedQuery:
    """Filters of the gallery feed. `states` filters outputs; with it, a generation without
    a matching output is left out. Without it, rejected outputs are hidden."""

    universe_id: UUID | None = None
    exploration_id: UUID | None = None
    entity_id: UUID | None = None
    media: Sequence[str] = ()
    statuses: Sequence[str] = ()
    backend_ids: Sequence[str] = ()
    states: Sequence[str] = ()


@dataclass(frozen=True)
class FeedItem:
    generation: models.Generation
    outputs: list[models.GenerationOutput] = field(default_factory=list)


def _same_cell(exploration: models.Exploration, parent: models.Generation) -> dict[str, Any] | None:
    """An edited sheet image is a new version of its cell (L2-03), as a redone one is."""
    sheet = parent.sheet or {}
    if parent.exploration_id != exploration.id or len(sheet.get("cells", [])) != 1:
        return None
    return dict(sheet)


class GenerationService:
    def __init__(
        self,
        session: AsyncSession,
        store: ObjectStore,
        backends: BackendPool,
        *,
        presign_ttl_s: int,
    ) -> None:
        self.session = session
        self.store = store
        self.backends = backends
        self.presign_ttl_s = presign_ttl_s

    # ------------------------------------------------------------------ pricing
    async def price(self, spec: GenerationSpec) -> Priced:
        """Check the spec against the model and its assets, and build the exact request."""
        caps = self.backends.capabilities(spec.backend_id)
        backend = self.backends.get(spec.backend_id)
        region = spec.region
        spec = await rescope(self.session, spec)  # the server says what each reference is
        refs = await resolve_references(self.session, self.store, spec, ttl_s=self.presign_ttl_s)
        # A zone the model takes as words is stored as it is sent (docs/plan.md 10); its mask,
        # checked with the rest, stays on the generation's `region`.
        try:
            spec = region_fallback(caps, spec)
        except ProviderError as exc:
            raise InvalidInput(exc.detail, field="spec_draft.region") from exc
        if spec.region is None and refs.mask is not None:
            refs = refs.model_copy(update={"mask": None})
        refs = as_sent(caps, refs)
        request = build_request(backend, spec, refs)
        units, unit = billing_units(caps, spec, refs)
        prices = self.backends.registry.prices
        known = spec.backend_id in prices
        return Priced(
            spec=spec,
            caps=caps,
            request=request,
            units=units,
            unit=unit,
            rate=prices.rate(spec.backend_id) if known else None,
            price_unit=prices.get(spec.backend_id).unit if known else None,
            refs=refs,
            region=region,
        )

    # ------------------------------------------------------------------ launch
    async def create(
        self,
        exploration: models.Exploration,
        priced: Priced,
        *,
        created_by: str,
        prompt_doc: PromptDoc | None = None,
        parent_generation_id: UUID | None = None,
        source_output_id: UUID | None = None,
        sheet: dict[str, Any] | None = None,
    ) -> models.Generation:
        """The `generations` row of a launch (status queued); the workflow takes it on. A
        sheet's generation carries its cells (`sheet`, ADR 0005)."""
        if exploration.status != "active":
            raise InvalidStateTransition(f"exploration {exploration.id} is archived")
        spec = priced.spec
        if source_output_id is None and spec.source_asset_id is not None:
            source_output_id = await self._output_of(exploration.universe_id, spec.source_asset_id)
        if source_output_id is not None:
            output = await self.session.get(models.GenerationOutput, source_output_id)
            if output is None:
                raise NotFound(f"generation output {source_output_id} not found")
            if output.asset_id != spec.source_asset_id:
                raise InvalidInput(
                    "source_output_id is not the spec's source_asset_id", field="source_output_id"
                )
            parent_generation_id = parent_generation_id or output.generation_id
        if parent_generation_id is not None:
            parent = await self.session.get(models.Generation, parent_generation_id)
            if parent is None or parent.universe_id != exploration.universe_id:
                raise NotFound(f"generation {parent_generation_id} does not exist in this universe")
            if sheet is None and spec.operator == "edit" and spec.media == "image":
                sheet = _same_cell(exploration, parent)
        generation = models.Generation(
            universe_id=exploration.universe_id,
            exploration_id=exploration.id,
            media=spec.media,
            operator=spec.operator,
            backend_id=spec.backend_id,
            model=priced.caps.model or spec.backend_id,
            spec=spec.model_dump(mode="json"),
            prompt_doc=None if prompt_doc is None else prompt_doc.model_dump(mode="json"),
            status="queued",
            estimated_usd=priced.usd,
            parent_generation_id=parent_generation_id,
            source_output_id=source_output_id,
            region=None if priced.region is None else priced.region.model_dump(mode="json"),
            instruction=spec.instruction,
            mode=exploration.mode,
            sheet=sheet,
            created_by=created_by,
        )
        self.session.add(generation)
        await self.session.flush()
        await self.session.refresh(generation)
        return generation

    async def create_in_episode(
        self,
        episode: models.Episode,
        universe_id: UUID,
        priced: Priced,
        *,
        created_by: str,
        shot_id: UUID | None = None,
        parent_generation_id: UUID | None = None,
        sheet: dict[str, Any] | None = None,
        instruction: str = "",
    ) -> models.Generation:
        """A generation of an episode (M5, ADR 0014): it spends on the episode's budget."""
        spec = priced.spec
        source_output_id = None
        if spec.source_asset_id is not None:
            source_output_id = await self._output_of(universe_id, spec.source_asset_id)
        generation = models.Generation(
            universe_id=universe_id,
            episode_id=episode.id,
            shot_id=shot_id,
            media=spec.media,
            operator=spec.operator,
            backend_id=spec.backend_id,
            model=priced.caps.model or spec.backend_id,
            spec=spec.model_dump(mode="json"),
            status="queued",
            estimated_usd=priced.usd,
            parent_generation_id=parent_generation_id,
            source_output_id=source_output_id,
            region=None if priced.region is None else priced.region.model_dump(mode="json"),
            instruction=instruction or spec.instruction,
            mode=episode.mode,
            sheet=sheet,
            created_by=created_by,
        )
        self.session.add(generation)
        await self.session.flush()
        await self.session.refresh(generation)
        return generation

    async def _output_of(self, universe_id: UUID, asset_id: UUID) -> UUID | None:
        """The output whose image or video is edited, when the caller did not say: the lineage
        is kept wherever the edit starts from (L2-03)."""
        o, g = models.GenerationOutput, models.Generation
        found: UUID | None = await self.session.scalar(
            select(o.id)
            .join(g, g.id == o.generation_id)
            .where(o.asset_id == asset_id, g.universe_id == universe_id)
            .order_by(g.created_at.desc())
            .limit(1)
        )
        return found

    async def get(self, generation_id: UUID, *, lock: bool = False) -> models.Generation:
        stmt = select(models.Generation).where(models.Generation.id == generation_id)
        found = await self.session.scalar(stmt.with_for_update() if lock else stmt)
        if found is None:
            raise NotFound(f"generation {generation_id} not found")
        return found

    async def outputs(
        self, generation_ids: Sequence[UUID], states: Sequence[str] = ()
    ) -> dict[UUID, list[models.GenerationOutput]]:
        o = models.GenerationOutput
        stmt = select(o).where(o.generation_id.in_(generation_ids)).order_by(o.index)
        stmt = stmt.where(o.state.in_(states)) if states else stmt
        found: dict[UUID, list[models.GenerationOutput]] = defaultdict(list)
        for row in await self.session.scalars(stmt):
            found[row.generation_id].append(row)
        return found

    async def children(self, generation_id: UUID) -> list[UUID]:
        """Generations made from this one (variation, edit, continuation)."""
        g = models.Generation
        stmt = select(g.id).where(g.parent_generation_id == generation_id).order_by(g.created_at)
        return list(await self.session.scalars(stmt))

    # ------------------------------------------------------------------ gallery feed
    async def feed(
        self,
        query: FeedQuery,
        *,
        after: tuple[datetime, UUID] | None = None,
        limit: int = 50,
    ) -> list[FeedItem]:
        """Most recent first, each with its outputs; `limit + 1` items tell if more follow."""
        if query.universe_id is None and query.exploration_id is None:
            raise InvalidInput("give universe_id or exploration_id", field="universe_id")
        g, o = models.Generation, models.GenerationOutput
        stmt = select(g).order_by(g.created_at.desc(), g.id.desc())
        if query.universe_id is not None:
            stmt = stmt.where(g.universe_id == query.universe_id)
        if query.exploration_id is not None:
            stmt = stmt.where(g.exploration_id == query.exploration_id)
        if query.entity_id is not None:
            e = models.Exploration
            stmt = stmt.join(e, e.id == g.exploration_id).where(e.entity_id == query.entity_id)
        if query.media:
            stmt = stmt.where(g.media.in_(query.media))
        if query.statuses:
            stmt = stmt.where(g.status.in_(query.statuses))
        if query.backend_ids:
            stmt = stmt.where(g.backend_id.in_(query.backend_ids))
        if query.states:
            matching = select(o.id).where(o.generation_id == g.id, o.state.in_(query.states))
            stmt = stmt.where(matching.exists())
        if after is not None:
            stmt = stmt.where(
                or_(g.created_at < after[0], and_(g.created_at == after[0], g.id < after[1]))
            )
        rows = list(await self.session.scalars(stmt.limit(limit + 1)))
        states = query.states or ("new", "kept")
        outputs = await self.outputs([r.id for r in rows], states)
        return [FeedItem(r, outputs.get(r.id, [])) for r in rows]

    # ------------------------------------------------------------------ outputs
    async def update_output(
        self,
        output_id: UUID,
        *,
        state: OutputState | None = None,
        rating: int | None = UNSET,
        tags: Sequence[str] | None = None,
        suggested_tags: Sequence[str] | None = None,
        attrs: ReferenceAttrs | None = None,
        note: str | None = UNSET,
    ) -> models.GenerationOutput:
        """Keep, reject (hidden, never deleted), rate, tag, describe or annotate an output."""
        output = await self.session.scalar(
            select(models.GenerationOutput)
            .where(models.GenerationOutput.id == output_id)
            .with_for_update()
        )
        if output is None:
            raise NotFound(f"generation output {output_id} not found")
        if suggested_tags is not None:
            output.suggested_tags = clean_tags(suggested_tags)
        if attrs is not None:
            output.attrs = merge_attrs(output.attrs, attrs)
        if state is not None:
            output.state = state
        if rating is not UNSET:
            if rating is not None and not 1 <= rating <= 5:
                raise InvalidInput("a rating goes from 1 to 5", field="rating")
            output.rating = rating
        if tags is not None:
            output.tags = clean_tags(tags)
        if note is not UNSET:
            output.note = (note or "").strip() or None
        await self.session.flush()
        return output

    async def update_outputs(
        self,
        output_ids: Sequence[UUID],
        *,
        add_tags: Sequence[str] = (),
        remove_tags: Sequence[str] = (),
        attrs: ReferenceAttrs | None = None,
        state: OutputState | None = None,
    ) -> list[models.GenerationOutput]:
        """One change on a selection, all or nothing; in the order of `output_ids`."""
        o = models.GenerationOutput
        found = {
            row.id: row
            for row in await self.session.scalars(
                select(o).where(o.id.in_(output_ids)).order_by(o.id).with_for_update()
            )
        }
        if missing := [str(i) for i in output_ids if i not in found]:
            raise NotFound(f"generation outputs not found: {', '.join(missing)}")
        added = clean_tags(add_tags)
        removed = {t.casefold() for t in clean_tags(remove_tags)}
        taken = {t.casefold() for t in added} | removed
        for output in found.values():
            if added or removed:
                tags = [t for t in [*output.tags, *added] if t.casefold() not in removed]
                output.tags = clean_tags(tags)
                output.suggested_tags = [
                    t for t in output.suggested_tags if t.casefold() not in taken
                ]
            if attrs is not None:
                output.attrs = merge_attrs(output.attrs, attrs)
            if state is not None:
                output.state = state
        await self.session.flush()
        return [found[i] for i in dict.fromkeys(output_ids)]
