"""Story level: the script the showrunner writes and the creator approves (gate 1)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from studio_core.ir.base import EntityRef, IRModel


class DialogueLine(IRModel):
    line_id: str  # "ep14.s2.l3", stable: lineage key
    speaker: EntityRef
    text: str
    delivery: str = ""  # "deadpan", "whispered"


class BeatIR(IRModel):
    beat_id: str
    purpose: Literal["hook", "setup", "turn", "payoff", "cliffhanger", "other"]
    summary: str
    location: EntityRef
    cast: list[EntityRef]
    dialogue: list[DialogueLine] = []
    proposed_events: list[dict[str, Any]] = []  # validated by ledger.events before use


class SceneIR(IRModel):
    scene_id: str
    location: EntityRef
    time_of_day: Literal["dawn", "day", "dusk", "night"]
    weather: str = ""
    beats: list[BeatIR]


class StoryIR(IRModel):
    episode_number: int
    title: str
    logline: str
    target_seconds: int = Field(ge=15, le=90)
    aspect: Literal["9:16", "16:9", "1:1"] = "9:16"
    scenes: list[SceneIR]
    threads_opened: list[str] = []
    threads_paid_off: list[str] = []
