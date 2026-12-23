"""The context pack of an episode's agent (docs/plan.md 14; ticket M5-05).

What the agent knows before it asks anything: the series, the rules, who is in the story and
in what state, then the open threads, the last episodes, the relationships, the facts and what
a search of the canon brings. The order is the priority: the pack is filled in that order up to
its budget of tokens, the first section that does not fit is cut at a line, and everything
after it is left out. The agent is told what was cut: it can still look it up.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from studio_core.agents.tools import PERSONS, CanonReader, summary_line
from studio_core.config import ContextPackConfig

CUT = "(more was left out for lack of room: look it up)"


@dataclass(frozen=True)
class Section:
    title: str
    entries: tuple[str, ...]  # whole or not at all, the most useful first


@dataclass(frozen=True)
class ContextPack:
    text: str
    tokens: int
    kept: tuple[str, ...]  # sections given in full
    cut: str | None = None  # the one cut short
    dropped: tuple[str, ...] = ()  # those after it


@dataclass(frozen=True)
class AgentTask:
    """What the pack is for."""

    series: str
    logline: str
    target_seconds: int
    aspect: str
    query: str  # the intent of the episode, and what is asked now
    entities: tuple[str, ...] = ()  # slugs the creator named; else those the query names


def tokens_of(text: str, chars_per_token: float) -> int:
    return -int(-len(text) // chars_per_token)


def truncate_by_priority(
    sections: Sequence[Section], budget_tokens: int, chars_per_token: float
) -> ContextPack:
    """The sections in order, never more than `budget_tokens`."""
    room = int(budget_tokens * chars_per_token)
    parts: list[str] = []
    used = 0
    kept: list[str] = []
    filled = [s for s in sections if s.entries]
    for n, section in enumerate(filled):
        lines = [f"## {section.title}"]
        size = len(lines[0]) + (2 if parts else 0)  # a blank line between sections
        for i, entry in enumerate(section.entries):
            more = i + 1 < len(section.entries) or n + 1 < len(filled)
            reserve = len(CUT) + 1 if more else 0  # room to say that something is missing
            if used + size + 1 + len(entry) + reserve > room:
                break
            lines.append(entry)
            size += 1 + len(entry)
        else:
            parts.append("\n".join(lines))
            used += size
            kept.append(section.title)
            continue
        whole = len(lines) == 1
        parts.append(CUT if whole else "\n".join([*lines, CUT]))
        text = "\n\n".join(parts)
        return ContextPack(
            text=text if len(text) <= room else text[:room],
            tokens=tokens_of(text[:room], chars_per_token),
            kept=tuple(kept),
            cut=None if whole else section.title,
            dropped=tuple(s.title for s in filled[n if whole else n + 1 :]),
        )
    text = "\n\n".join(parts)
    return ContextPack(text=text, tokens=tokens_of(text, chars_per_token), kept=tuple(kept))


def sections_for(task: AgentTask, canon: CanonReader, config: ContextPackConfig) -> list[Section]:
    """Everything the pack may say, by priority."""
    named = [s for s in task.entities if s in canon.entities]
    named += [s for s in canon.named_in(task.query) if s not in named]
    if len(canon.entities) <= config.full_states:
        # A small canon is given whole, whoever the intent names first.
        named += [s for s in canon.entities if s not in named]
    others = [s for s in canon.entities if s not in named]
    people = [s for s in named if canon.entities[s].kind in PERSONS]
    return [
        Section(
            "The series",
            tuple(
                line
                for line in (
                    f"{task.series}: {task.logline}" if task.logline else task.series,
                    f"Episode {canon.number}, {task.target_seconds} seconds, {task.aspect}.",
                )
            ),
        ),
        Section("Rules of the universe", tuple(canon.rules_for(named if others else None))),
        Section("Who and what is in the story", tuple(canon.entity(s) for s in named)),
        Section("Also in the canon", tuple(canon.one_line(s) for s in others)),
        Section("Open threads", tuple(canon.threads()[: config.threads])),
        Section(
            "Last episodes", tuple(summary_line(s) for s in canon.summaries[: config.summaries])
        ),
        Section("Relationships", tuple(canon.relationships(people))),
        Section("Facts, and who knows them", tuple(canon.facts())),
        Section(
            "What else the canon says",
            tuple(f"- {p}" for p in canon.search(task.query, config.search)),
        ),
    ]


def build_context_pack(
    task: AgentTask, canon: CanonReader, config: ContextPackConfig, chars_per_token: float
) -> ContextPack:
    return truncate_by_priority(
        sections_for(task, canon, config), config.budget_tokens, chars_per_token
    )


__all__ = [
    "CUT",
    "AgentTask",
    "ContextPack",
    "Section",
    "build_context_pack",
    "sections_for",
    "truncate_by_priority",
]
