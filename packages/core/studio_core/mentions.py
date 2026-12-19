"""Mentions (docs/plan.md 16 and 17.13, ticket U1-06).

`suggest` answers the `@` picker and the ⌘K palette: entities of a universe ranked by how
well their name matches what was typed (exact, prefix, word prefix, substring, then
similarity for typos), accents and case ignored. `lookup` reads entities by id, so a mention
always shows the entity's current name. `resolve_prompt` checks that every mention of a
`PromptDoc` points to an entity of the universe and refreshes labels and slugs: the id is
what counts, the label is only the name at the time of typing.

Until migration 0005 (L1-01) adds `entities.lifecycle` and `entities.thumbnail_asset_id`,
every entity is canonical (the default of that migration) and the thumbnail is the one of
its first approved reference, anchors first.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import MentionsConfig
from studio_core.db import models
from studio_core.errors import InvalidInput
from studio_core.ir import EntityRef, MentionSegment, PromptDoc

# Rank of a match, best first.
EXACT, PREFIX, WORD_PREFIX, SLUG, SUBSTRING, SIMILAR = range(6)


@dataclass(frozen=True, slots=True)
class Mention:
    id: UUID
    universe_id: UUID
    kind: str
    slug: str
    name: str
    lifecycle: str
    thumbnail_asset_id: UUID | None
    summary: str


def fold(text: str) -> str:
    """Lower case without accents: "Élodie" and "elodie" are the same search."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).strip()


def match_rank(query: str, name: str, slug: str, min_similarity: float) -> int | None:
    """How `name` (or `slug`) answers `query`, both already folded; None when it does not."""
    if not query:
        return SUBSTRING
    if name == query:
        return EXACT
    if name.startswith(query):
        return PREFIX
    if any(word.startswith(query) for word in name.replace("-", " ").split()):
        return WORD_PREFIX
    if query in slug:
        return SLUG
    if query in name:
        return SUBSTRING
    # A typo: compare with the start of the name, as long as what was typed.
    head = name[: max(len(query), 1)]
    if SequenceMatcher(None, query, head).ratio() >= min_similarity:
        return SIMILAR
    return None


async def _thumbnails(session: AsyncSession, entity_ids: Sequence[UUID]) -> dict[UUID, UUID]:
    """Thumbnail asset of each entity's first approved reference, anchors first."""
    if not entity_ids:
        return {}
    ci = models.CapsuleItem
    rows = await session.execute(
        select(ci.entity_id, models.Asset)
        .join(models.Asset, models.Asset.id == ci.asset_id)
        .where(ci.entity_id.in_(entity_ids), ci.status == "approved")
        .order_by(ci.entity_id, ci.is_anchor.desc(), ci.created_at, ci.id)
    )
    out: dict[UUID, UUID] = {}
    for entity_id, asset in rows.all():
        if entity_id in out:
            continue
        thumb = asset.meta.get("thumbnail_asset_id")
        if thumb:
            out[entity_id] = UUID(thumb)
        elif asset.kind == "image":
            out[entity_id] = asset.id
    return out


async def _mentions(session: AsyncSession, entities: Sequence[models.Entity]) -> list[Mention]:
    thumbs = await _thumbnails(session, [e.id for e in entities])
    return [
        Mention(
            id=e.id,
            universe_id=e.universe_id,
            kind=e.kind,
            slug=e.slug,
            name=e.name,
            lifecycle="canonical",
            thumbnail_asset_id=thumbs.get(e.id),
            summary=e.description_short,
        )
        for e in entities
    ]


async def suggest(
    session: AsyncSession,
    universe_id: UUID,
    query: str,
    config: MentionsConfig,
    kinds: Sequence[str] = (),
) -> list[Mention]:
    """At most `config.limit` entities, best match first, then by name."""
    stmt = select(models.Entity).where(models.Entity.universe_id == universe_id)
    if kinds:
        stmt = stmt.where(models.Entity.kind.in_(kinds))
    q = fold(query.removeprefix("@"))
    ranked: list[tuple[int, str, models.Entity]] = []
    for entity in (await session.scalars(stmt)).all():
        name = fold(entity.name)
        rank = match_rank(q, name, fold(entity.slug), config.min_similarity)
        if rank is not None:
            ranked.append((rank, name, entity))
    ranked.sort(key=lambda r: (r[0], r[1], str(r[2].id)))
    return await _mentions(session, [entity for _, _, entity in ranked[: config.limit]])


async def lookup(
    session: AsyncSession, universe_id: UUID, entity_ids: Sequence[UUID]
) -> list[Mention]:
    """Entities of the universe among `entity_ids`, in the order asked; others are left out."""
    if not entity_ids:
        return []
    rows = await session.scalars(
        select(models.Entity).where(
            models.Entity.universe_id == universe_id, models.Entity.id.in_(entity_ids)
        )
    )
    by_id = {e.id: e for e in rows.all()}
    return await _mentions(session, [by_id[i] for i in dict.fromkeys(entity_ids) if i in by_id])


@dataclass(frozen=True, slots=True)
class ResolvedPrompt:
    prompt: PromptDoc
    mentions: list[Mention]


async def resolve_prompt(
    session: AsyncSession, universe_id: UUID, prompt: PromptDoc
) -> ResolvedPrompt:
    """The prompt with each mention's current name and slug; an unknown id is refused."""
    ids = [ref.entity_id for ref in prompt.mentioned()]
    found = {m.id: m for m in await lookup(session, universe_id, ids)}
    missing = [str(i) for i in ids if i not in found]
    if missing:
        raise InvalidInput(
            "the prompt mentions entities that are not in this universe",
            field="prompt.segments",
            entity_ids=missing,
        )
    segments = [
        MentionSegment(
            entity=EntityRef(entity_id=s.entity.entity_id, slug=found[s.entity.entity_id].slug),
            label=found[s.entity.entity_id].name,
        )
        if isinstance(s, MentionSegment)
        else s
        for s in prompt.segments
    ]
    return ResolvedPrompt(
        prompt=PromptDoc(segments=segments, language=prompt.language),
        mentions=[found[i] for i in ids],
    )
