"""IR base types (docs/plan.md, section 9). `studio_core.ir` depends on nothing else.

Rules: extra="forbid" everywhere (an LLM output with an unknown field is rejected),
immutable objects, readable stable ids (`ep14.sh04`) next to database UUIDs. Any schema
change bumps `ir_version` and adds a converter (and an ADR: the IR is a contract).
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

IR_VERSION = "1"

# story_pos packs (episode, scene, beat, shot) in 16 bits each (docs/plan.md, section 8).
MAX_EPISODE = (1 << 15) - 1  # bigint is signed
MAX_LEVEL = (1 << 16) - 1


class IRModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ir_version: Literal["1"] = "1"


class EntityRef(IRModel):
    entity_id: UUID
    slug: str  # readable in prompts and logs


def story_pos(episode: int, scene: int = 0, beat: int = 0, shot: int = 0) -> int:
    """Sortable story time. Episode 0 holds the universe's founding facts."""
    if not 0 <= episode <= MAX_EPISODE:
        raise ValueError(f"episode out of range: {episode}")
    for name, value in (("scene", scene), ("beat", beat), ("shot", shot)):
        if not 0 <= value <= MAX_LEVEL:
            raise ValueError(f"{name} out of range: {value}")
    return (episode << 48) | (scene << 32) | (beat << 16) | shot


def split_story_pos(pos: int) -> tuple[int, int, int, int]:
    return (pos >> 48, (pos >> 32) & MAX_LEVEL, (pos >> 16) & MAX_LEVEL, pos & MAX_LEVEL)


def end_of_episode(episode: int) -> int:
    """Largest story_pos inside an episode (inclusive bound for "as of the end of ep. N")."""
    return story_pos(episode, MAX_LEVEL, MAX_LEVEL, MAX_LEVEL)


class StoryTime(IRModel):
    episode: int = Field(ge=0, le=MAX_EPISODE)
    scene: int = Field(ge=0, le=MAX_LEVEL)
    beat: int = Field(default=0, ge=0, le=MAX_LEVEL)
    shot: int = Field(default=0, ge=0, le=MAX_LEVEL)

    @property
    def pos(self) -> int:
        return story_pos(self.episode, self.scene, self.beat, self.shot)

    @classmethod
    def from_pos(cls, pos: int) -> StoryTime:
        episode, scene, beat, shot = split_story_pos(pos)
        return cls(episode=episode, scene=scene, beat=beat, shot=shot)
