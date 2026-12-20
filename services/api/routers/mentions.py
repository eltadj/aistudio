"""Mentions: `@` suggestions, current names, prompts resolved (docs/plan.md 16; U1-06)."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from services.api.deps import SessionDep, UiConfigDep, require_user
from services.api.routers.universes import get_universe
from studio_core import mentions
from studio_core.ir import PromptDoc
from studio_core.ledger.events import EntityKind

router = APIRouter(tags=["mentions"], dependencies=[Depends(require_user)])

Lifecycle = Literal["draft", "candidate", "approved", "canonical", "archived"]


class MentionOut(BaseModel):
    id: UUID
    universe_id: UUID
    kind: EntityKind
    slug: str
    name: str
    lifecycle: Lifecycle
    thumbnail_asset_id: UUID | None = Field(
        description="Thumbnail of the entity's main image, read by GET /assets/{id}/content"
    )
    summary: str = Field(description="One line for the identity card")
    capsule_version: int | None = Field(
        default=None, description="Capsule version on main, for a canonical entity (the seal)"
    )

    @classmethod
    def of(cls, m: mentions.Mention) -> MentionOut:
        return cls.model_validate(m, from_attributes=True)


@router.get("/mentions", response_model=list[MentionOut])
async def suggest_mentions(
    session: SessionDep,
    ui: UiConfigDep,
    universe_id: UUID,
    q: str = "",
    kinds: Annotated[list[EntityKind] | None, Query()] = None,
    ids: Annotated[list[UUID] | None, Query(max_length=100)] = None,
) -> list[MentionOut]:
    """Entities matching `q` (exact, prefix, word prefix, substring, then similarity; case
    and accents ignored), best first, at most `mentions.limit` of config/ui.yaml. With
    `ids`, those entities instead, in that order: a mention shows the current name."""
    await get_universe(session, universe_id)
    if ids:
        found = await mentions.lookup(session, universe_id, ids)
    else:
        found = await mentions.suggest(session, universe_id, q, ui.mentions, kinds or ())
    return [MentionOut.of(m) for m in found]


class PromptResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    universe_id: UUID
    prompt: PromptDoc


class PromptResolveOut(BaseModel):
    prompt: PromptDoc = Field(description="The prompt with each mention's current name")
    text: str = Field(description="The prompt as a person reads it")
    mentions: list[MentionOut] = Field(description="Mentioned entities, first mention first")


@router.post("/prompts/resolve", response_model=PromptResolveOut)
async def resolve_prompt(body: PromptResolveIn, session: SessionDep) -> PromptResolveOut:
    """Check that every mention points to an entity of the universe (422 otherwise) and
    give the prompt back with current names: the entity id is what counts."""
    await get_universe(session, body.universe_id)
    resolved = await mentions.resolve_prompt(session, body.universe_id, body.prompt)
    return PromptResolveOut(
        prompt=resolved.prompt,
        text=resolved.prompt.plain_text(),
        mentions=[MentionOut.of(m) for m in resolved.mentions],
    )
