"""M1-01: IR models — unknown fields rejected, lossless JSON round trip, schemas exported."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from studio_core.ir import (
    Defect,
    DefectCode,
    GenerationUnitIR,
    ReferenceItem,
    ReferencePackage,
    RefRole,
    RepairPlan,
    RepairStep,
    ShotIR,
    StoryIR,
    StoryTime,
    end_of_episode,
    split_story_pos,
    story_pos,
)
from tests.factories import MIRA, shot, story

ROOT = Path(__file__).resolve().parents[2]


def _samples() -> list[object]:
    sh = shot()
    return [
        story(),
        sh,
        GenerationUnitIR(
            unit_id="ep14.uA", shot_ids=[sh.shot_id], duration_s=5, aspect="9:16", shots=[sh]
        ),
        ReferencePackage(
            items=[
                ReferenceItem(
                    asset_id=uuid.uuid4(),
                    sha256="f" * 64,
                    media="image",
                    role=RefRole.IDENTITY,
                    entity=MIRA,
                    label="Mira, three-quarter left",
                    reason="anchor",
                )
            ],
            planner_version="rules-1",
            dropped=["mira/outfit-rain: wrong outfit"],
        ),
        Defect(
            code=DefectCode.OUTFIT_MISMATCH,
            shot_id=sh.shot_id,
            entity=MIRA,
            t_start_ms=0,
            t_end_ms=1200,
            severity="high",
            confidence=0.91,
            evidence={"frames": [3, 7], "vlm": {"verdict": False}},
            description="Mira wears her rain coat instead of the uniform.",
        ),
        RepairPlan(
            take_id=uuid.uuid4(),
            steps=[
                RepairStep(
                    operator="edit",
                    defect_codes=[DefectCode.OUTFIT_MISMATCH],
                    instruction="Put Mira in her laundromat uniform. Change nothing else.",
                    expected_cost_usd=0.8,
                    predicted_success=0.5,
                )
            ],
        ),
    ]


@pytest.mark.parametrize("obj", _samples(), ids=lambda o: type(o).__name__)
def test_json_round_trip_is_lossless(obj: object) -> None:
    model = type(obj)
    text = obj.model_dump_json()  # type: ignore[attr-defined]
    again = model.model_validate_json(text)  # type: ignore[attr-defined]
    assert again == obj
    assert again.model_dump_json() == text


def test_unknown_fields_are_rejected_at_every_level() -> None:
    data = story().model_dump(mode="json")
    data["mood"] = "cosy"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        StoryIR.model_validate(data)

    data = story().model_dump(mode="json")
    data["scenes"][0]["beats"][0]["camera"] = "wide"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        StoryIR.model_validate(data)


def test_ir_objects_are_immutable() -> None:
    s = shot()
    with pytest.raises(ValidationError):
        s.duration_s = 9  # type: ignore[misc]


def test_field_constraints() -> None:
    data = story().model_dump(mode="json")
    data["target_seconds"] = 120
    with pytest.raises(ValidationError):
        StoryIR.model_validate(data)
    data = shot().model_dump(mode="json")
    data["duration_s"] = 0.2
    with pytest.raises(ValidationError):
        ShotIR.model_validate(data)
    with pytest.raises(ValidationError):
        StoryTime(episode=40_000, scene=0)


def test_ir_version_is_pinned() -> None:
    data = shot().model_dump(mode="json")
    assert data["ir_version"] == "1"
    data["ir_version"] = "2"
    with pytest.raises(ValidationError):
        ShotIR.model_validate(data)


levels = st.integers(min_value=0, max_value=(1 << 16) - 1)
episodes = st.integers(min_value=0, max_value=(1 << 15) - 1)


@given(episodes, levels, levels, levels)
def test_story_pos_round_trip(e: int, s: int, b: int, sh: int) -> None:
    pos = story_pos(e, s, b, sh)
    assert 0 <= pos < 1 << 63
    assert split_story_pos(pos) == (e, s, b, sh)
    assert StoryTime.from_pos(pos).pos == pos
    assert pos <= end_of_episode(e) < story_pos(e + 1) if e < (1 << 15) - 1 else True


@given(st.tuples(episodes, levels, levels, levels), st.tuples(episodes, levels, levels, levels))
def test_story_pos_preserves_order(a: tuple[int, ...], b: tuple[int, ...]) -> None:
    assert (a < b) == (story_pos(*a) < story_pos(*b))


def test_committed_schema_and_types_are_up_to_date() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "export_schemas", ROOT / "scripts/export_schemas.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = (ROOT / "packages/ts-types/schemas/ir.schema.json").read_text()
    assert committed == module.render(module.build_schema()), "run scripts/export_schemas.py"
    schema = json.loads(committed)
    assert set(schema["properties"]) == {
        "StoryIR",
        "ShotIR",
        "GenerationUnitIR",
        "ReferencePackage",
        "Defect",
        "RepairPlan",
        "PromptDoc",
        "EntityProfile",
        "GenerationSpec",
        "ReferenceOverride",
        "CapsuleManifest",
        "ContinuitySheet",
        "ContinuityNote",
        "FilmEdit",
    }
    ts = (ROOT / "packages/ts-types/src/ir.ts").read_text()
    for name in (
        "StoryIR",
        "ShotIR",
        "ShotContract",
        "Predicate",
        "ReferencePackage",
        "Defect",
        "PromptDoc",
        "MentionSegment",
        "GenerationSpec",
        "SpecReference",
        "Region",
        "ReferenceOverride",
        "CapsuleManifest",
    ):
        assert f"export interface {name} " in ts
