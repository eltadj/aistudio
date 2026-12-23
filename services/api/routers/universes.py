"""Universes, their entities, ledger events and lint rules (docs/plan.md, section 16)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

import yaml
from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.canon_schemas import StoryMapOut
from services.api.deps import (
    HumanDep,
    LinterDep,
    SessionDep,
    SettingsDep,
    UiConfigDep,
    UserDep,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.pagination import (
    DEFAULT_LIMIT,
    CursorQuery,
    LimitQuery,
    Page,
    decode_cursor,
    encode_cursor,
)
from services.api.schemas import (
    ChangeSetOut,
    DemoUniverseOut,
    EntityCreatedOut,
    EntityIn,
    EntityOut,
    EntityPage,
    EventOut,
    LibraryEntityOut,
    LibraryFacetsOut,
    Lifecycle,
    RulesIn,
    RulesOut,
    UniverseIn,
    UniverseOut,
    UniversePatch,
    UniverseStyleIn,
)
from studio_core.db import models
from studio_core.errors import ChangeSetInvalid, InvalidInput, NotFound
from studio_core.ids import uuid7
from studio_core.ir.base import MAX_EPISODE, end_of_episode, story_pos
from studio_core.lab.style import StyleService
from studio_core.learning.canaries import UNIVERSE as TRIALS
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import EntityCreated, EventOp
from studio_core.ledger.lint.rules import parse_rules, rule_refs
from studio_core.ledger.seed import load_spec, seed_universe
from studio_core.ledger.store import MAIN, EventStore, create_universe
from studio_core.library import LibraryQuery, library, sort_key
from studio_core.storymap import StoryMaps

router = APIRouter(tags=["universes"], dependencies=[Depends(require_user)])

DEMO_FILE = "demo/moon_laundromat.yaml"  # under CONFIG_DIR


async def get_universe(session: AsyncSession, universe_id: UUID) -> models.Universe:
    universe = await session.get(models.Universe, universe_id)
    if universe is None:
        raise NotFound(f"universe {universe_id} does not exist")
    return universe


# ------------------------------------------------------------------ universes
@router.get("/universes", response_model=Page[UniverseOut])
async def list_universes(
    session: SessionDep,
    slug: str | None = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[UniverseOut]:
    """Oldest first; `slug` finds one universe by its slug. That of the trial clips of the models
    is not one of the creator's: « Qualité » shows them."""
    stmt = (
        select(models.Universe)
        .where(models.Universe.slug != TRIALS)
        .order_by(models.Universe.created_at, models.Universe.id)
    )
    if slug is not None:
        stmt = stmt.where(models.Universe.slug == slug)
    if (after := decode_cursor(cursor, 2)) is not None:
        created, uid = datetime.fromisoformat(after[0]), UUID(after[1])
        stmt = stmt.where(
            or_(
                models.Universe.created_at > created,
                and_(models.Universe.created_at == created, models.Universe.id > uid),
            )
        )
    rows = list((await session.execute(stmt.limit(limit + 1))).scalars())
    items = [UniverseOut.of(u) for u in rows[:limit]]
    more = len(rows) > limit
    return Page(
        items=items,
        next_cursor=encode_cursor(items[-1].created_at.isoformat(), items[-1].id) if more else None,
    )


@router.post("/universes", status_code=201, response_model=UniverseOut)
async def create(body: UniverseIn, session: SessionDep, idem: IdempotencyDep) -> JSONResponse:
    if (replay := await idem.replay(session)) is not None:
        return replay
    universe = await create_universe(
        session, slug=body.slug, name=body.name, bible_md=body.bible_md, style=body.style
    )
    await session.refresh(universe)
    return await idem.respond(session, 201, UniverseOut.of(universe))


@router.post(
    "/universes/demo",
    status_code=201,
    response_model=DemoUniverseOut,
    responses={200: {"model": DemoUniverseOut, "description": "Already imported"}},
)
async def import_demo(session: SessionDep, settings: SettingsDep) -> JSONResponse:
    """Seed « Moon Laundromat » (config/demo) as `scripts/seed_demo_universe.py` does:
    201 the first time, 200 with the same universe afterwards (idempotent)."""
    spec = load_spec(settings.config_dir / DEMO_FILE)
    result = await seed_universe(session, spec)
    universe = await get_universe(session, result.universe_id)
    body = DemoUniverseOut(universe=UniverseOut.of(universe), created=result.created)
    return JSONResponse(body.model_dump(mode="json"), status_code=201 if result.created else 200)


@router.get("/universes/{universe_id}", response_model=UniverseOut)
async def read(universe_id: UUID, session: SessionDep) -> UniverseOut:
    return UniverseOut.of(await get_universe(session, universe_id))


@router.patch("/universes/{universe_id}", response_model=UniverseOut)
async def update(
    universe_id: UUID,
    body: UniversePatch,
    session: SessionDep,
    human: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """The name, the bible and the style of a universe are a person's decision."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    universe = await get_universe(session, universe_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is None:
            raise InvalidInput(f"{field} cannot be null")
        setattr(universe, field, value)
    await session.flush()
    return await idem.respond(session, 200, UniverseOut.of(universe))


@router.put("/universes/{universe_id}/style", response_model=UniverseOut)
async def adopt_style(
    universe_id: UUID,
    body: UniverseStyleIn,
    session: SessionDep,
    human: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Adopt style images and a guide as the universe's official art direction (L2-06): a
    person's decision, an agent gets 403. The next Lab images follow the first image."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    universe = await StyleService(session).adopt(
        universe_id, anchors=body.anchors, guide=body.guide
    )
    return await idem.respond(session, 200, UniverseOut.of(universe))


# ------------------------------------------------------------------ entities
@router.get("/universes/{universe_id}/entities", response_model=EntityPage)
async def list_entities(
    universe_id: UUID,
    session: SessionDep,
    ui: UiConfigDep,
    kind: Annotated[list[str] | None, Query()] = None,
    lifecycle: Annotated[list[Lifecycle] | None, Query()] = None,
    tag: Annotated[list[str] | None, Query(description="Every tag given")] = None,
    q: Annotated[str, Query(max_length=200, description="Name, slug, summary or tag")] = "",
    slug: str | None = None,
    branch: str = MAIN,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> EntityPage:
    """Entities visible on `branch` as library cards, best match for `q` first, then by name.

    `kind`, `lifecycle` and `tag` take several values (any kind, any lifecycle, every tag);
    drafts and archived entities only show when `lifecycle` asks for them. `facets` count what each
    value would leave, the other filters applied.
    """
    await get_universe(session, universe_id)
    found = await library(
        session,
        universe_id,
        LibraryQuery(
            kinds=frozenset(kind or ()),
            lifecycles=frozenset(lifecycle or ()),
            tags=frozenset(tag or ()),
            text=q,
        ),
        min_similarity=ui.mentions.min_similarity,
        described_from=ui.library.described_from,
        visible=await EventStore(session).visible_entities_subquery(universe_id, branch),
        tag_facets=ui.library.tag_facets,
    )
    items = [i for i in found.items if slug is None or i.entity.slug == slug]
    if (after := decode_cursor(cursor, 3)) is not None:
        last = (int(after[0]), str(after[1]), str(after[2]))
        items = [i for i in items if sort_key(i) > last]
    page = items[:limit]
    return EntityPage(
        items=[LibraryEntityOut.card(i) for i in page],
        next_cursor=encode_cursor(*sort_key(page[-1])) if len(items) > limit else None,
        facets=LibraryFacetsOut.of(found.facets),
    )


@router.post("/universes/{universe_id}/entities", status_code=201, response_model=EntityCreatedOut)
async def create_entity(
    universe_id: UUID,
    body: EntityIn,
    session: SessionDep,
    user: UserDep,
    linter: LinterDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Create an entity through a change set authored by the caller."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    await get_universe(session, universe_id)
    entity_id = uuid7()
    created = EntityCreated(
        kind=body.kind,
        slug=body.slug,
        name=body.name,
        description_short=body.description_short,
        core=body.core,
    )
    cs = await ChangeSetService(session, linter).propose(
        universe_id,
        body.branch,
        [EventOp(subject_id=entity_id, at=body.at, event=created)],
        author_kind="human",
        author=user,
        summary=f"Create {body.kind} {body.name}",
    )
    if cs.status != "applied":
        report = ChangeSetService.report_of(cs)
        raise ChangeSetInvalid(
            f"the entity was not created:\n{report.to_text()}",
            validation=report.model_dump(mode="json"),
        )
    entity = await session.get(models.Entity, entity_id)
    assert entity is not None
    await session.refresh(entity)
    out = EntityCreatedOut(entity=EntityOut.of(entity), change_set=ChangeSetOut.of(cs))
    return await idem.respond(session, 201, out)


# ------------------------------------------------------------------ events
@router.get("/universes/{universe_id}/events", response_model=Page[EventOut])
async def list_events(
    universe_id: UUID,
    session: SessionDep,
    branch: str = MAIN,
    subject: UUID | None = None,
    type: Annotated[list[str] | None, Query(description="Event types to keep")] = None,
    from_pos: Annotated[int | None, Query(ge=0)] = None,
    to_pos: Annotated[int | None, Query(ge=0)] = None,
    episode: Annotated[
        int | None, Query(ge=0, le=MAX_EPISODE, description="Instead of from_pos and to_pos")
    ] = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = DEFAULT_LIMIT,
) -> Page[EventOut]:
    """Ledger query, in `seq` order (the order decisions were recorded)."""
    await get_universe(session, universe_id)
    if episode is not None:
        from_pos, to_pos = story_pos(episode), end_of_episode(episode)
    after = decode_cursor(cursor, 1)
    events = await EventStore(session).read(
        universe_id,
        branch,
        subject_id=subject,
        types=type,
        from_pos=from_pos,
        to_pos=to_pos,
        after_seq=int(after[0]) if after else None,
        order="seq",
        limit=limit + 1,
    )
    items = [EventOut.of(e) for e in events[:limit]]
    return Page(
        items=items, next_cursor=encode_cursor(items[-1].seq) if len(events) > limit else None
    )


@router.get("/universes/{universe_id}/story", response_model=StoryMapOut)
async def read_story(universe_id: UUID, session: SessionDep) -> StoryMapOut:
    """The map of the story, episode after episode: the threads left open, who is there, what
    changes for them and the versions of their capsule; what an episode being made brings is
    `planned`."""
    await get_universe(session, universe_id)
    return StoryMapOut.of(await StoryMaps(session).of(universe_id))


# ------------------------------------------------------------------ rules
def _rules_out(config: dict[str, Any]) -> RulesOut:
    rules = parse_rules(config)
    text = config.get("rules_yaml")
    if not isinstance(text, str):
        text = yaml.safe_dump(
            {"rules": [r.model_dump(exclude_defaults=True) for r in rules]},
            sort_keys=False,
            allow_unicode=True,
        )
    return RulesOut(yaml=text, rules=rules)


@router.get("/universes/{universe_id}/rules", response_model=RulesOut)
async def read_rules(universe_id: UUID, session: SessionDep) -> RulesOut:
    return _rules_out((await get_universe(session, universe_id)).config)


@router.put("/universes/{universe_id}/rules", response_model=RulesOut)
async def write_rules(
    universe_id: UUID, body: RulesIn, session: SessionDep, _person: HumanDep, idem: IdempotencyDep
) -> JSONResponse:
    """Replace the lint rules (a person's decision). Every entity a rule names must exist in
    the universe."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    universe = await get_universe(session, universe_id)
    try:
        data = yaml.safe_load(body.yaml) or {}
    except yaml.YAMLError as exc:
        raise InvalidInput(f"invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise InvalidInput("the YAML document must be a mapping with a 'rules' list")
    rules = parse_rules(data)
    known = {
        f"{kind}:{slug}"
        for kind, slug in (
            await session.execute(
                select(models.Entity.kind, models.Entity.slug).where(
                    models.Entity.universe_id == universe_id
                )
            )
        ).all()
    }
    unknown = sorted({ref for rule in rules for ref in rule_refs(rule)} - known)
    if unknown:
        raise InvalidInput(f"rules name unknown entities: {', '.join(unknown)}", refs=unknown)
    universe.config = {
        **universe.config,
        "rules": [r.model_dump(mode="json") for r in rules],
        "rules_yaml": body.yaml,
    }
    await session.flush()
    return await idem.respond(session, 200, _rules_out(universe.config))
