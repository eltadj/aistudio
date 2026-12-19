"""Prompts with mentions (docs/plan.md, section 9, revision 2; ADR 0004).

A `PromptDoc` is what the user typed: text segments, mentions bound to an entity id and
inline media references. Mentions are never plain "@Name" text: the label is only the name
at the time of typing (for logs); the entity id is what the reference planner follows.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from studio_core.ir.base import EntityRef, IRModel


class TextSegment(IRModel):
    kind: Literal["text"] = "text"
    text: str


class MentionSegment(IRModel):
    kind: Literal["mention"] = "mention"
    entity: EntityRef  # stable id; the displayed label follows the current name
    label: str = Field(min_length=1)  # name at the time of typing (readable in logs)


class RefSegment(IRModel):
    kind: Literal["ref"] = "ref"
    asset_id: UUID  # "this image", dropped inside the text


Segment = Annotated[TextSegment | MentionSegment | RefSegment, Field(discriminator="kind")]


class PromptDoc(IRModel):
    segments: list[Segment] = []
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")

    @model_validator(mode="after")
    def _not_blank(self) -> PromptDoc:
        if self.segments and not any(
            not isinstance(s, TextSegment) or s.text.strip() for s in self.segments
        ):
            raise ValueError("a prompt with segments needs some text, a mention or a ref")
        return self

    @classmethod
    def of_text(cls, text: str, language: str = "en") -> PromptDoc:
        return cls(segments=[TextSegment(text=text)] if text else [], language=language)

    def plain_text(self) -> str:
        """The prompt as a person reads it: mentions by their label, refs as [image]."""
        parts: list[str] = []
        for segment in self.segments:
            match segment:
                case TextSegment(text=text):
                    parts.append(text)
                case MentionSegment(label=label):
                    parts.append(f"@{label}")
                case RefSegment():
                    parts.append("[image]")
        return "".join(parts)

    def mentioned(self) -> list[EntityRef]:
        """Mentioned entities, first occurrence order, without duplicates."""
        seen: dict[UUID, EntityRef] = {}
        for segment in self.segments:
            if isinstance(segment, MentionSegment):
                seen.setdefault(segment.entity.entity_id, segment.entity)
        return list(seen.values())

    def ref_asset_ids(self) -> list[UUID]:
        return list(dict.fromkeys(s.asset_id for s in self.segments if isinstance(s, RefSegment)))
