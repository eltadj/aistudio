"""Cache keys and the build graph of an episode (docs/plan.md 11; ticket M4-06).

An artifact is named by what it is made from: `cache_key(kind, inputs)`. Nothing is ever
marked dirty: change a line, and the clip that says it has another key, which is not in the
store yet; every other clip keeps its key and its video. The edges say who is made from whom

    line -> audio -> unit -> shot -> episode -> export

so that « what must be made again if this changes » is a walk down the graph.

A unit's key is computed on what the provider receives (model, prompt, the files in order,
settings), not on our ids or versions: renumbering a shot, or a planner that ends up with the
same request, costs nothing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from studio_core.ir.lab import GenerationSpec
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import DialogueLine
from studio_core.providers.base import canonical_json

ArtifactKind = Literal[
    "line",
    "audio",
    "keyframe",
    "last_frame",
    "transcript",
    "judgement",
    "unit",
    "shot",
    "animatic",
    "montage",
    "episode",
    "export",
    "wide",
]


def cache_key(kind: ArtifactKind, inputs: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json({**inputs, "kind": kind}).encode()).hexdigest()


@dataclass(frozen=True)
class Node:
    """An artifact, made or to make."""

    kind: ArtifactKind
    inputs: Mapping[str, Any]
    parents: tuple[str, ...] = ()  # cache keys

    @property
    def key(self) -> str:
        return cache_key(self.kind, self.inputs)


def line_node(line: DialogueLine) -> Node:
    return Node(
        "line",
        {
            "speaker": str(line.speaker.entity_id),
            "text": line.text,
            "delivery": line.delivery,
        },
    )


def last_frame_node(video_sha256: str) -> Node:
    """The last image of a clip, from which the next one carries on."""
    return Node("last_frame", {"video": video_sha256})


def request_inputs(spec: GenerationSpec, model: str) -> dict[str, Any]:
    """What a provider receives, by the content of the files and not by our ids."""
    return {
        "backend_id": spec.backend_id,
        "model": model,
        "operator": spec.operator,
        "prompt": spec.prompt,
        "references": [
            {"sha256": r.item.sha256, "media": r.item.media, "role": r.item.role.value}
            for r in spec.references
        ],
        "params": spec.params,
    }


def unit_node(spec: GenerationSpec, model: str, lines: Sequence[DialogueLine] = ()) -> Node:
    """A clip: exactly what its provider is asked for."""
    return Node(
        "unit",
        request_inputs(spec, model),
        parents=tuple(dict.fromkeys(line_node(line).key for line in lines)),
    )


@dataclass(frozen=True)
class Graph:
    """The artifacts of an episode, by key."""

    nodes: Mapping[str, Node] = field(default_factory=dict)

    @classmethod
    def of(cls, nodes: Iterable[Node]) -> Graph:
        return cls({n.key: n for n in nodes})

    def of_kind(self, kind: ArtifactKind) -> dict[str, Node]:
        return {k: n for k, n in self.nodes.items() if n.kind == kind}

    def descendants(self, key: str) -> set[str]:
        """Everything made from `key`, directly or not."""
        found: set[str] = set()
        turn = {key}
        while turn:
            turn = {k for k, n in self.nodes.items() if turn & set(n.parents)} - found
            found |= turn
        return found


def episode_graph(units: Sequence[tuple[Node, Sequence[ShotIR]]]) -> Graph:
    """The graph of an episode: the lines of each unit, its shots cut out of it, the edit."""
    nodes: list[Node] = []
    shots: list[Node] = []
    for unit, members in units:
        nodes += [line_node(line) for shot in members for line in shot.dialogue]
        nodes.append(unit)
        start = 0.0
        for shot in members:
            end = round(start + shot.duration_s, 3)
            shots.append(
                Node(
                    "shot",
                    {"unit": unit.key, "start_s": start, "end_s": end},
                    parents=(unit.key,),
                )
            )
            start = end
    order = [s.key for s in shots]
    nodes += shots
    if order:
        nodes.append(Node("episode", {"shots": order}, parents=tuple(dict.fromkeys(order))))
    return Graph.of(nodes)


__all__ = [
    "ArtifactKind",
    "Graph",
    "Node",
    "cache_key",
    "episode_graph",
    "last_frame_node",
    "line_node",
    "request_inputs",
    "unit_node",
]
