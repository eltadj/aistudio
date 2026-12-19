"""M3-04: prompt dialects (compiler/dialects). The compiler (M4) renders a generation unit
with the dialect named by the model, then puts the text in GenerationSpec.prompt."""

from __future__ import annotations

import pytest

from studio_core.compiler.dialects import render_prompt, timeline
from studio_core.errors import ConfigError
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.providers.base import ResolvedReference, ResolvedReferences
from tests.factories import LAUNDROMAT, MIRA, asset_uuid
from tests.factories import generation_unit as unit
from tests.snapshots import assert_snapshot


def refs() -> ResolvedReferences:
    def ref(media: str, i: int, role: RefRole, entity=MIRA) -> ResolvedReference:  # type: ignore[no-untyped-def]
        return ResolvedReference(
            item=ReferenceItem(
                asset_id=asset_uuid(media, i),
                sha256=f"{i:064x}",
                media=media,  # type: ignore[arg-type]
                role=role,
                entity=entity,
                label=f"{media}-{i}",
                reason="test",
            ),
            url=f"https://cdn.test/{media}/{i}",
        )

    return ResolvedReferences(
        items=[
            ref("image", 0, RefRole.IDENTITY),
            ref("image", 1, RefRole.LOCATION_PLATE, LAUNDROMAT),
            ref("image", 2, RefRole.STYLE, None),
            ref("audio", 0, RefRole.VOICE),
        ]
    )


def test_muse_video_dialect_snapshot() -> None:
    text = render_prompt("muse_video", unit(), refs())
    lines = text.splitlines()
    assert lines[0] == "Shot 1, 0-2s: medium close-up, slow push-in."
    assert "Mira @Image1 raises the scarf." in text
    assert "Setting: Laundromat @Image2." in text
    assert 'Mira, voice @Audio1: "That\'s the sock!"' in text
    assert lines[-1] == "Style: @Image3. Keep every character exactly as in their reference images."
    assert all(line == line.strip() and "  " not in line for line in lines)
    assert_snapshot("dialects/muse_video", {"prompt": text})


def test_timeline_and_unknown_dialect() -> None:
    assert [(t.start_s, t.end_s) for t in timeline(unit())] == [(0.0, 2.0), (2.0, 6.0)]
    with pytest.raises(ConfigError, match="unknown prompt dialect"):
        render_prompt("nope", unit(), refs())
