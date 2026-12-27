"""M4-06: cache keys and the graph of an episode. Acceptance: a changed line invalidates its
clip and what comes from it, nothing else (the database side is in test_episode_compiler)."""

from __future__ import annotations

import uuid
from pathlib import Path

from studio_core.buildgraph import Graph, Node, cache_key, episode_graph, line_node, unit_node
from studio_core.compiler.emit import emit
from studio_core.ir.generation import GenerationUnitIR
from studio_core.ir.lab import SpecReference
from studio_core.ir.shot import ShotIR
from studio_core.providers.registry import load_capabilities
from tests.factories import ref_item, shot

MODELS = load_capabilities(Path(__file__).resolve().parents[2] / "config")
MODEL, HEYGEN = MODELS.get("fal.muse-video-2"), MODELS.get("fal.heygen-video-1")
REFS = [SpecReference(item=ref_item("image", 0), source="auto", scope="canonical")]


def saying(n: int, text: str) -> ShotIR:
    base = shot(n)
    return base.model_copy(
        update={
            "dialogue": [base.dialogue[0].model_copy(update={"line_id": f"l{n}", "text": text})]
        }
    )


def node(*shots: ShotIR, refs: list[SpecReference] = REFS, key: str = "ep14.uA") -> Node:
    unit = GenerationUnitIR(
        unit_id=key,
        shot_ids=[s.shot_id for s in shots],
        duration_s=10,
        aspect="9:16",
        shots=list(shots),
    )
    spec = emit(unit, refs, MODEL, planner_version="rules-1")
    return unit_node(spec, "m", [line for s in shots for line in s.dialogue])


def graph(third: str = "Three.") -> tuple[Graph, list[Node]]:
    groups = [[saying(1, "One."), saying(2, "Two.")], [saying(3, third)], [saying(4, "Four.")]]
    units = [node(*g) for g in groups]
    return episode_graph(list(zip(units, groups, strict=True))), units


def test_a_changed_line_reaches_its_clip_its_shot_and_the_episode() -> None:
    before, units = graph()
    after, changed = graph("Three, and a half.")
    assert [a.key == b.key for a, b in zip(units, changed, strict=True)] == [True, False, True]
    gone = set(before.nodes) - set(after.nodes)
    assert sorted(before.nodes[k].kind for k in gone) == ["episode", "line", "shot", "unit"]
    line = line_node(saying(3, "Three.").dialogue[0])
    assert before.descendants(line.key) == gone - {line.key}
    assert before.descendants(units[0].key) >= {
        k for k, n in before.of_kind("shot").items() if units[0].key in n.parents
    }
    assert before.descendants(next(iter(before.of_kind("episode")))) == set()


def test_the_key_of_a_clip_is_what_its_model_receives() -> None:
    clip = node(saying(1, "One."))
    # Our numbers and ids are not sent: the same request is the same clip.
    assert node(saying(1, "One."), key="ep14.uF").key == clip.key
    renumbered = saying(1, "One.").model_copy(update={"shot_id": "ep14.sh09"})
    assert node(renumbered).key == clip.key
    same_file = [REFS[0].model_copy(update={"source": "manual"})]
    same_file[0] = same_file[0].model_copy(
        update={"item": REFS[0].item.model_copy(update={"asset_id": uuid.uuid4()})}
    )
    assert node(saying(1, "One."), refs=same_file).key == clip.key
    # What the model was set to is sent too (ST-51).
    unit = GenerationUnitIR(
        unit_id="ep14.uA", shot_ids=["ep14.sh01"], duration_s=10, aspect="9:16", shots=[shot(1)]
    )
    plain, fine = (
        emit(unit, REFS, HEYGEN, planner_version="rules-1", manner=manner)
        for manner in (None, {"resolution": "1080p"})
    )
    assert fine.params == {**plain.params, "resolution": "1080p"}
    assert unit_node(plain, "m", []).key != unit_node(fine, "m", []).key
    # Another file, another order, another word: another clip.
    other = SpecReference(item=ref_item("image", 2), source="auto", scope="canonical")
    assert node(saying(1, "One."), refs=[other]).key != clip.key
    two, turned = node(saying(1, "One."), refs=[*REFS, other]), [other, *REFS]
    assert node(saying(1, "One."), refs=turned).key != two.key
    assert node(saying(1, "Won.")).key != clip.key


def test_a_key_depends_on_the_kind_and_not_on_the_order_of_the_inputs() -> None:
    assert cache_key("shot", {"a": 1, "b": 2}) == cache_key("shot", {"b": 2, "a": 1})
    assert cache_key("shot", {"a": 1}) != cache_key("unit", {"a": 1})
    assert episode_graph([]).nodes == {}
