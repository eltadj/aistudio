"""Event catalogue v1 (docs/plan.md, section 8).

Each payload is a Pydantic model discriminated by `type`. Adding a type = a model here,
a reducer in `projections.py` and a test. Payloads are stored without `type` (the column
`events.type` holds it).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from studio_core.ir.base import StoryTime

EntityKind = Literal["character", "location", "prop", "outfit", "voice", "creature", "faction"]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=80)]
Side = Literal["left", "right", "both", "none"]


class EventPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EntityCreated(EventPayload):
    type: Literal["EntityCreated"] = "EntityCreated"
    kind: EntityKind
    slug: Slug
    name: str = Field(min_length=1)
    description_short: str = ""  # used by detection (Grounding DINO)
    core: dict[str, Any] = {}  # identity core: face, silhouette, palette…


class CoreAttributeSet(EventPayload):
    """Changes the identity core. Always needs human approval."""

    type: Literal["CoreAttributeSet"] = "CoreAttributeSet"
    attr: str = Field(min_length=1)
    value: Any


class SurfaceAttributeSet(EventPayload):
    type: Literal["SurfaceAttributeSet"] = "SurfaceAttributeSet"
    attr: str = Field(min_length=1)
    value: Any


class OutfitChanged(EventPayload):
    type: Literal["OutfitChanged"] = "OutfitChanged"
    outfit_slug: Slug


class ConditionChanged(EventPayload):
    """Injury, bandage, carried object… `active=False` ends the condition."""

    type: Literal["ConditionChanged"] = "ConditionChanged"
    condition: str = Field(min_length=1)
    body_part: str = ""
    side: Side = "none"
    visible: bool = True
    active: bool = True


class Moved(EventPayload):
    type: Literal["Moved"] = "Moved"
    location_id: UUID
    mark: str | None = None


class PropTransferred(EventPayload):
    """Holder (character) or place (location) of a prop. None = nowhere / unknown."""

    type: Literal["PropTransferred"] = "PropTransferred"
    prop_id: UUID
    from_ref: UUID | None = None
    to_ref: UUID | None = None


class PropTransformed(EventPayload):
    type: Literal["PropTransformed"] = "PropTransformed"
    prop_id: UUID
    into_slug: Slug
    description: str


class FactDeclared(EventPayload):
    type: Literal["FactDeclared"] = "FactDeclared"
    fact_id: Slug
    statement: str
    truth: bool = True


class KnowledgeGained(EventPayload):
    type: Literal["KnowledgeGained"] = "KnowledgeGained"
    character_id: UUID
    fact_id: Slug
    belief: bool = True  # what the character believes about the fact


class RelationshipChanged(EventPayload):
    type: Literal["RelationshipChanged"] = "RelationshipChanged"
    a: UUID
    b: UUID
    kind: str = Field(min_length=1)  # trust, rivalry…
    value: float = Field(ge=-1, le=1)


class EmotionSet(EventPayload):
    type: Literal["EmotionSet"] = "EmotionSet"
    character_id: UUID
    label: str
    valence: float = Field(ge=-1, le=1)
    arousal: float = Field(ge=0, le=1)


class ThreadOpened(EventPayload):
    type: Literal["ThreadOpened"] = "ThreadOpened"
    thread_id: Slug
    setup: str


class ThreadPaidOff(EventPayload):
    type: Literal["ThreadPaidOff"] = "ThreadPaidOff"
    thread_id: Slug
    payoff: str


class AnomalyRecorded(EventPayload):
    """Assumed exception to a lint rule (e.g. "dryer 7")."""

    type: Literal["AnomalyRecorded"] = "AnomalyRecorded"
    rule_id: str = Field(min_length=1)
    description: str


class EpisodePublished(EventPayload):
    type: Literal["EpisodePublished"] = "EpisodePublished"
    episode_id: UUID | None = None
    branch: str = ""


class Retcon(EventPayload):
    """Explicitly replaces an earlier event; replacement facts follow as new events."""

    type: Literal["Retcon"] = "Retcon"
    supersedes: UUID
    reason: str = Field(min_length=1)


class CapsuleVersionPublished(EventPayload):
    """A new canonical version of the entity's capsule from this story time on (revision 2).
    Earlier story times keep the version they had, so published episodes keep their
    references. The manifest (`CapsuleManifest`) is an asset addressed by its sha256."""

    type: Literal["CapsuleVersionPublished"] = "CapsuleVersionPublished"
    entity_id: UUID
    version: int = Field(ge=1)
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


AnyEvent = Annotated[
    EntityCreated
    | CoreAttributeSet
    | SurfaceAttributeSet
    | OutfitChanged
    | ConditionChanged
    | Moved
    | PropTransferred
    | PropTransformed
    | FactDeclared
    | KnowledgeGained
    | RelationshipChanged
    | EmotionSet
    | ThreadOpened
    | ThreadPaidOff
    | AnomalyRecorded
    | EpisodePublished
    | Retcon
    | CapsuleVersionPublished,
    Field(discriminator="type"),
]
EVENT_ADAPTER: TypeAdapter[AnyEvent] = TypeAdapter(AnyEvent)
EVENT_TYPES: tuple[str, ...] = (
    "EntityCreated",
    "CoreAttributeSet",
    "SurfaceAttributeSet",
    "OutfitChanged",
    "ConditionChanged",
    "Moved",
    "PropTransferred",
    "PropTransformed",
    "FactDeclared",
    "KnowledgeGained",
    "RelationshipChanged",
    "EmotionSet",
    "ThreadOpened",
    "ThreadPaidOff",
    "AnomalyRecorded",
    "EpisodePublished",
    "Retcon",
    "CapsuleVersionPublished",
)
# Events whose subject is an entity (subject_id required).
SUBJECT_REQUIRED = frozenset(
    {
        "EntityCreated",
        "CoreAttributeSet",
        "SurfaceAttributeSet",
        "OutfitChanged",
        "ConditionChanged",
        "Moved",
        "PropTransferred",
        "PropTransformed",
        "KnowledgeGained",
        "RelationshipChanged",
        "EmotionSet",
        "CapsuleVersionPublished",
    }
)


def parse_event(type_: str, payload: dict[str, Any]) -> AnyEvent:
    return EVENT_ADAPTER.validate_python({**payload, "type": type_})


def payload_json(event: EventPayload) -> dict[str, Any]:
    """JSON payload as stored in `events.payload` (without the `type` key)."""
    data = event.model_dump(mode="json")
    data.pop("type", None)
    return data


def natural_subject(event: AnyEvent) -> UUID | None:
    """Subject implied by the payload itself, when there is one."""
    match event:
        case PropTransferred() | PropTransformed():
            return event.prop_id
        case KnowledgeGained() | EmotionSet():
            return event.character_id
        case RelationshipChanged():
            return event.a
        case CapsuleVersionPublished():
            return event.entity_id
        case _:
            return None


def referenced_entities(event: AnyEvent) -> set[UUID]:
    """Entity ids the payload points to (besides the subject)."""
    match event:
        case Moved():
            return {event.location_id}
        case PropTransferred():
            return {r for r in (event.prop_id, event.from_ref, event.to_ref) if r is not None}
        case PropTransformed():
            return {event.prop_id}
        case KnowledgeGained() | EmotionSet():
            return {event.character_id}
        case RelationshipChanged():
            return {event.a, event.b}
        case _:
            return set()


def touches_core(event: AnyEvent) -> bool:
    return isinstance(event, CoreAttributeSet) or (
        isinstance(event, EntityCreated) and bool(event.core)
    )


def conflict_keys(subject_id: UUID | None, event: AnyEvent) -> set[tuple[str, str]]:
    """(subject, attribute) pairs an event writes; two events sharing one conflict."""
    s = str(subject_id) if subject_id else ""
    match event:
        case EntityCreated():
            return {(s, "created"), (f"slug:{event.slug}", "entity")}
        case CoreAttributeSet():
            return {(s, f"core.{event.attr}")}
        case SurfaceAttributeSet():
            return {(s, f"surface.{event.attr}")}
        case OutfitChanged():
            return {(s, "outfit")}
        case ConditionChanged():
            return {(s, f"condition.{event.condition}.{event.body_part}.{event.side}")}
        case Moved():
            return {(s, "location")}
        case PropTransferred():
            return {(str(event.prop_id), "holder")}
        case PropTransformed():
            return {(str(event.prop_id), "form")}
        case FactDeclared():
            return {(f"fact:{event.fact_id}", "truth")}
        case KnowledgeGained():
            return {(str(event.character_id), f"knowledge.{event.fact_id}")}
        case RelationshipChanged():
            a, b = sorted((str(event.a), str(event.b)))
            return {(a, f"rel.{b}.{event.kind}")}
        case EmotionSet():
            return {(str(event.character_id), "emotion")}
        case ThreadOpened() | ThreadPaidOff():
            return {(f"thread:{event.thread_id}", "status")}
        case Retcon():
            return {(f"event:{event.supersedes}", "retcon")}
        case CapsuleVersionPublished():
            return {(s, "capsule_version")}
        case _:  # AnomalyRecorded, EpisodePublished: additive, never conflict
            return set()


class EventOp(BaseModel):
    """A proposed event, as found in `change_sets.ops`.

    Give either `story_pos` or `at` (readable story time). `subject_id` may be omitted when
    the payload implies it (prop, character, relationship side `a`).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject_id: UUID | None = None
    story_pos: int | None = Field(default=None, ge=0)
    at: StoryTime | None = None
    event: AnyEvent
    source_ref: str = ""  # e.g. "ep14.s2.l3" or "script:beat ep14.s1.b2"

    @model_validator(mode="after")
    def _normalise(self) -> EventOp:
        if (self.story_pos is None) == (self.at is None):
            raise ValueError("give exactly one of story_pos or at")
        implied = natural_subject(self.event)
        if implied is not None:
            if self.subject_id is not None and self.subject_id != implied:
                raise ValueError(
                    f"subject_id {self.subject_id} contradicts the payload's subject {implied}"
                )
            object.__setattr__(self, "subject_id", implied)
        if self.event.type in SUBJECT_REQUIRED and self.subject_id is None:
            raise ValueError(f"{self.event.type} needs a subject_id")
        return self

    @property
    def pos(self) -> int:
        if self.story_pos is not None:
            return self.story_pos
        assert self.at is not None
        return self.at.pos


class StoredEvent(BaseModel):
    """An event as read back from the ledger."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    seq: int
    universe_id: UUID
    branch: str
    type: str
    subject_id: UUID | None
    story_pos: int
    event: AnyEvent
    source: dict[str, Any]
    change_set_id: UUID | None = None
    decided_at: datetime
    superseded_by: UUID | None = None
