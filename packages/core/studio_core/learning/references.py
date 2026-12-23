"""Which images to send with a clip, learned from the clips right the first time (docs/plan.md 11
and 15; ADR 0019; ticket M9-06).

`plan_references` keeps its hard rules whatever is learned: the official image, the outfit of
that moment, the visible conditions, the place. What may move is what fills the room left: how
much the camera counts, how many images, of whom. Each way of doing it is a few settings in
`config/learning.yaml`; no code.

Nothing is tried before a person decided on enough clips. Then half of the new clips try a way
picked by Thompson sampling (the more often a way was right for this kind of shot, the more
often it is picked, a little known one now and then) and half keep the rules: that is the A/B
test. After its last clip, the learned choice stays if it was right as often as the rules, and
the rules come back for every clip if it was not.

A clip keeps the way it was given for good (`ReferencePackage.planner_version`), so compiling it
again asks for the same thing.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from random import Random
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.compiler.references import PLANNER_VERSION
from studio_core.config import LabReferencesConfig, ReferenceLearningConfig
from studio_core.learning.outcomes import FirstPass, Outcomes

RULES = "rules"  # the way of `rules-2`, which the learned choice may pick too
Stage = Literal["off", "waiting", "trial", "kept", "dropped"]


@dataclass(frozen=True, slots=True)
class Try:
    """A clip decided on, and the way its images were chosen."""

    way: str
    learned: bool  # picked by what was learned; False: the rules, the other half of the test
    shot_class: str
    kept: bool
    reward: float  # 0 when it was not right, else how good the checks found it


def tries_of(first: Iterable[FirstPass], config: ReferenceLearningConfig) -> list[Try]:
    """The clips that say something of the ways tried now. Those of an older test do not."""
    found = []
    for f in first:
        way = _way(f.planner_version, config)
        if way is None:
            continue
        good = 1.0 if f.said is None else f.said
        found.append(
            Try(
                way,
                f.planner_version != PLANNER_VERSION,
                f.shot_class,
                f.kept,
                good if f.kept else 0.0,
            )
        )
    return found


def _way(version: str | None, config: ReferenceLearningConfig) -> str | None:
    if version == PLANNER_VERSION:
        return RULES
    prefix, _, way = (version or "").partition(":")
    known = way == RULES or way in config.ways
    return way if prefix == f"learned-{config.version}" and known else None


def share(tries: Sequence[Try]) -> float | None:
    """The part that was right the first time."""
    return sum(t.kept for t in tries) / len(tries) if tries else None


class ReferencePolicy:
    """Which way a clip gets, from what came of the others. Pure."""

    def __init__(self, config: ReferenceLearningConfig, tries: Sequence[Try]) -> None:
        self.config = config
        self.tries = list(tries)
        self.learned = [t for t in tries if t.learned]
        self.rules = [t for t in tries if not t.learned]

    @property
    def stage(self) -> Stage:
        config = self.config
        if not config.ways:
            return "off"
        if len(self.tries) < config.needed:
            return "waiting"
        if len(self.learned) < config.trial * config.share:
            return "trial"
        found, before = share(self.learned), share(self.rules)
        return "kept" if before is None or (found or 0) >= before else "dropped"

    def choose(self, unit_id: UUID, shot_class: str) -> str:
        """The planner version of a new clip. The same clip always gets the same answer."""
        config = self.config
        part = {"trial": config.share, "kept": config.share_after}.get(self.stage, 0.0)
        dice = Random(str(unit_id))
        if dice.random() >= part:
            return PLANNER_VERSION
        same = [t for t in self.tries if t.shot_class == shot_class]
        known = same if len(same) >= config.by_class_from else self.tries
        best, luck = RULES, -1.0
        for way in (RULES, *config.ways):
            rewards = [t.reward for t in known if t.way == way]
            good = sum(rewards)
            draw = dice.betavariate(1 + good, 1 + len(rewards) - good)
            if draw > luck:
                best, luck = way, draw
        return f"learned-{config.version}:{best}"


def settings_of(
    version: str | None, config: ReferenceLearningConfig | None, lab: LabReferencesConfig
) -> LabReferencesConfig:
    """How `plan_references` fills the room left, the way this version says, of whichever test it
    was: a clip keeps the way it was given. A way that is no longer in the configuration is done
    by the rules."""
    test, _, way = (version or "").partition(":")
    if config is None or not test.startswith("learned-") or way not in config.ways:
        return lab
    changes = config.ways[way].model_dump(exclude={"label"}, exclude_none=True)
    return LabReferencesConfig.model_validate({**lab.model_dump(), **changes})


class ReferenceLearning:
    def __init__(self, session: AsyncSession, config: ReferenceLearningConfig) -> None:
        self.session = session
        self.config = config

    async def policy(self) -> ReferencePolicy:
        if not self.config.ways:
            return ReferencePolicy(self.config, [])
        first = await Outcomes(self.session).first_passes()
        return ReferencePolicy(self.config, tries_of(first, self.config))


__all__ = [
    "RULES",
    "ReferenceLearning",
    "ReferencePolicy",
    "Stage",
    "Try",
    "settings_of",
    "share",
    "tries_of",
]
