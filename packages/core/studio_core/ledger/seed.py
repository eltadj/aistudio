"""Seed a universe from a YAML description (config/demo/moon_laundromat.yaml).

The universe, its entities, its lint rules and its canon history are written through the
normal paths: entities and events go through human change sets on `main`, rules through the
same validation as `PUT /universes/{id}/rules`. Entity ids are fixed in the file, so seeding
twice is a no-op.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import ChangeSetInvalid, InvalidInput
from studio_core.ir.base import StoryTime
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import EntityCreated, EventOp
from studio_core.ledger.lint import CanonLinter
from studio_core.ledger.lint.rules import RULE_REF, parse_rules, rule_refs, split_ref
from studio_core.ledger.store import MAIN, create_universe
from studio_core.logging import get_logger

log = get_logger(__name__)

REF_FIELDS = ("prop_id", "from_ref", "to_ref", "location_id", "character_id", "a", "b")


class UniverseInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    name: str
    bible_md: str = ""
    style: dict[str, Any] = {}


class EntitySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    ref: str = Field(pattern=RULE_REF)
    name: str
    description_short: str = ""
    core: dict[str, Any] = {}


class EventSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: dict[str, int]
    subject: str | None = Field(default=None, pattern=RULE_REF)
    event: dict[str, Any]


class UniverseSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    universe: UniverseInfo
    entities: list[EntitySpec] = []
    rules: list[dict[str, Any]] = []
    events: list[EventSpec] = []

    def ids(self) -> dict[str, UUID]:
        return {e.ref: e.id for e in self.entities}

    def entity_ops(self) -> list[EventOp]:
        ops: list[EventOp] = []
        for e in self.entities:
            kind, slug = split_ref(e.ref)
            created = EntityCreated.model_validate(
                {
                    "kind": kind,
                    "slug": slug,
                    "name": e.name,
                    "description_short": e.description_short,
                    "core": e.core,
                }
            )
            ops.append(EventOp(subject_id=e.id, story_pos=0, event=created))
        return ops

    def history_ops(self) -> list[EventOp]:
        ids = self.ids()

        def resolve(ref: Any) -> Any:
            if ref is None:
                return None
            if ref not in ids:
                raise InvalidInput(f"unknown entity ref '{ref}' in the seed events")
            return str(ids[ref])

        ops: list[EventOp] = []
        for spec in self.events:
            event = dict(spec.event)
            for key in REF_FIELDS:
                if key in event:
                    event[key] = resolve(event[key])
            ops.append(
                EventOp.model_validate(
                    {
                        "subject_id": resolve(spec.subject),
                        "at": StoryTime.model_validate({"scene": 0, **spec.at}),
                        "event": event,
                    }
                )
            )
        return ops


class SeedResult(BaseModel):
    universe_id: UUID
    created: bool
    entities: int = 0
    events: int = 0
    rules: int = 0


def load_spec(path: Path) -> UniverseSpec:
    return UniverseSpec.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


async def seed_universe(
    session: AsyncSession,
    spec: UniverseSpec,
    *,
    author: str = "seed",
    linter: CanonLinter | None = None,
) -> SeedResult:
    existing = (
        await session.execute(
            select(models.Universe).where(models.Universe.slug == spec.universe.slug)
        )
    ).scalar_one_or_none()
    if existing is not None:
        log.info("seed.skipped", universe=spec.universe.slug, reason="already exists")
        return SeedResult(universe_id=existing.id, created=False)

    info = spec.universe
    universe = await create_universe(
        session, slug=info.slug, name=info.name, bible_md=info.bible_md, style=info.style
    )
    service = ChangeSetService(session, linter)
    batches = [("entities", spec.entity_ops()), ("history", spec.history_ops())]
    counts: dict[str, int] = {}
    for summary, ops in batches:
        if not ops:
            continue
        cs = await service.propose(
            universe.id, MAIN, ops, author_kind="human", author=author, summary=f"seed: {summary}"
        )
        if cs.status != "applied":
            report = ChangeSetService.report_of(cs)
            raise ChangeSetInvalid(f"seed {summary} was refused:\n{report.to_text()}")
        counts[summary] = len(ops)

    rules = parse_rules({"rules": spec.rules})
    unknown = sorted({ref for r in rules for ref in rule_refs(r)} - set(spec.ids()))
    if unknown:
        raise InvalidInput(f"seed rules name unknown entities: {', '.join(unknown)}")
    universe.config = {**universe.config, "rules": [r.model_dump(mode="json") for r in rules]}
    await session.flush()
    log.info("seed.done", universe=info.slug, **counts, rules=len(rules))
    return SeedResult(
        universe_id=universe.id,
        created=True,
        entities=counts.get("entities", 0),
        events=counts.get("history", 0),
        rules=len(rules),
    )
