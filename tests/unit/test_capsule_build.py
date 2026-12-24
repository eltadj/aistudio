"""L1-08: the capsule checklist, identity scores and the fingerprint embedder (pure parts)."""

from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from studio_core.assets import FingerprintEmbedder
from studio_core.assets.embeddings import cosine
from studio_core.config import (
    CapsuleCheck,
    CapsulesConfig,
    load_capsules_config,
    load_lab_presets,
)
from studio_core.errors import ConfigError
from studio_core.lab.capsule_build import check_coverage, identity_scores
from studio_core.lab.sheets import SheetSetRequest, expand_set
from studio_core.media.fingerprint import fake_metadata, fingerprint_png
from tests.conftest import ROOT

CONFIG = ROOT / "config"
PRESETS = load_lab_presets(CONFIG)
CAPSULES = load_capsules_config(CONFIG, PRESETS)
CHECKS = CAPSULES.checklists["character"]
CELLS = {
    name: expand_set(PRESETS, "character", SheetSetRequest(set=name)).cells
    for name in ("views", "expressions", "in_set")
}


def item(role: str, *, yaw: int | None = None, anchor: bool = False, **attrs: Any) -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(), role=role, view_yaw=yaw, is_anchor=anchor, attrs=attrs, embedding=None
    )


def by_key(results: list[Any]) -> dict[str, Any]:
    return {r.key: r for r in results}


def test_six_views_and_an_anchor_meet_the_required_lines() -> None:
    approved = [item("anchor", yaw=0, anchor=True)] + [
        item("view", yaw=y) for y in (2, -40, 50, -90, 95, -180)
    ]
    results = by_key(check_coverage(CHECKS, CELLS, approved, tolerance=22))
    assert results["anchor"].ok and results["views"].ok
    assert all(r.ok for r in results.values() if r.required)
    assert not results["expressions"].ok and results["expressions"].needed == 4
    assert results["voice"].needed == 1 and results["voice"].covered == 0


def test_a_view_too_far_from_its_cell_leaves_it_missing() -> None:
    approved = [item("view", yaw=y) for y in (0, -45, 45, -90, 90, 150)]
    views = by_key(check_coverage(CHECKS, CELLS, approved, tolerance=22))["views"]
    assert [s.key for s in views.missing] == ["back"]
    assert (views.covered, views.needed, views.ok) == (5, 6, False)


def test_a_front_anchor_covers_the_front_cell_and_expressions_match_by_name() -> None:
    approved = [
        item("anchor", yaw=0, anchor=True),
        item("expression", expression="Joy"),
        item("expression", expression="anger"),
        item("view", expression="sadness"),  # not an expression reference
    ]
    results = by_key(check_coverage(CHECKS, CELLS, approved, tolerance=22))
    assert [s.key for s in results["views"].slots if s.covered_by] == ["front"]
    assert [s.key for s in results["expressions"].slots if s.covered_by] == ["joy", "anger"]


def test_somebody_drawn_in_a_set_fills_their_own_line_only() -> None:
    """ST-41: that image does not show their shape as a plain view does, and the other way."""
    approved = [
        item("anchor", yaw=0, anchor=True),
        item("view", yaw=45, preset="in_set.outdoors"),
        item("view", yaw=-45, preset="views.three_quarter_left"),
    ]
    results = by_key(check_coverage(CHECKS, CELLS, approved, tolerance=22))
    assert [s.key for s in results["views"].slots if s.covered_by] == [
        "front",
        "three_quarter_left",
    ]
    line = results["in_set"]
    assert [s.key for s in line.slots if s.covered_by] == ["outdoors"]
    assert (line.needed, line.ok, line.required) == (2, False, False)


def test_identity_scores_flag_what_is_far_from_the_anchors() -> None:
    def embedded(vector: list[float]) -> Any:
        found = item("view")
        found.embedding = vector
        return found

    anchor = embedded([1.0, 0.0, 0.0])
    near, far = embedded([0.9, 0.1, 0.0]), embedded([0.0, 1.0, 0.0])
    scores = {s.item_id: s for s in identity_scores([anchor, near, far], [anchor], 0.75)}
    assert scores[anchor.id].identity == 1.0 and not scores[anchor.id].below
    assert scores[near.id].identity == pytest.approx(0.9939, abs=1e-3)
    assert scores[far.id].below and scores[far.id].identity == 0.0
    assert identity_scores([near], [], 0.75) == []


def test_the_fingerprint_embedder_follows_the_identity_reference() -> None:
    embedder = FingerprintEmbedder()
    concept = fingerprint_png(64, 96, (120, 80, 200), [1] * 8, fake_metadata("a" * 64, 0, []))
    other = fingerprint_png(64, 96, (20, 180, 60), [2] * 8, fake_metadata("b" * 64, 1, []))
    concept_sha = hashlib.sha256(concept).hexdigest()
    view = fingerprint_png(64, 96, (5, 5, 5), [3] * 8, fake_metadata("c" * 64, 2, [concept_sha]))
    assert embedder.identity(view) == concept_sha
    assert embedder.identity(concept) == concept_sha
    assert cosine(embedder.vector_for(view), embedder.vector_for(concept)) > 0.85
    assert abs(cosine(embedder.vector_for(other), embedder.vector_for(concept))) < 0.2
    assert embedder.vector_for(view) == embedder.vector_for(view)  # deterministic
    assert embedder.identity(b"not a png") == hashlib.sha256(b"not a png").hexdigest()

    # A concept made from a sketch (keyframe) is a new identity; its sheet is of it.
    sketch_sha = "d" * 64
    drawn = fingerprint_png(
        64, 96, (9, 9, 9), [4] * 8, fake_metadata("e" * 64, 0, [sketch_sha], ["keyframe"])
    )
    drawn_sha = hashlib.sha256(drawn).hexdigest()
    styled = fingerprint_png(
        64,
        96,
        (7, 7, 7),
        [5] * 8,
        fake_metadata("f" * 64, 0, [sketch_sha, drawn_sha], ["style", "identity"]),
    )
    assert embedder.identity(drawn) == drawn_sha
    assert embedder.identity(styled) == drawn_sha


@pytest.mark.parametrize(
    "raw",
    [
        {"key": "x", "label": "X", "anchor": True, "role": "view", "min": 1},
        {"key": "x", "label": "X", "role": "view"},
        {"key": "x", "label": "X", "role": "view", "sheet_set": "views"},
    ],
)
def test_a_checklist_line_says_what_it_counts(raw: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        CapsuleCheck.model_validate(raw)


def test_a_checklist_names_known_sheet_sets(tmp_path: Any) -> None:
    (tmp_path / "capsules.yaml").write_text(
        "identity_threshold: 0.7\nyaw_tolerance_deg: 20\nchecklists:\n  character:\n"
        "    - {key: views, label: Vues, role: view, sheet_set: turnaround, match: view_yaw}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="turnaround"):
        load_capsules_config(tmp_path, PRESETS)
    assert isinstance(load_capsules_config(tmp_path), CapsulesConfig)
