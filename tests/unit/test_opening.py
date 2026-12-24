"""What a new video of the Lab starts from (ST-37)."""

from __future__ import annotations

from uuid import UUID

import pytest

from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import SpecReference
from studio_core.lab.opening import FirstFrame, frames_of, with_frames

A, B, C = (UUID(int=n) for n in (1, 2, 3))


@pytest.mark.parametrize(
    ("placed", "starts"),
    [
        ({"dropped": [A]}, (A,)),
        ({"dropped": [A], "mentions": True}, (A,)),  # whoever is mentioned is in the picture
        ({"dropped": [A], "added": [B], "brought": [C]}, (A,)),
        ({"added": [B]}, (B,)),  # imported beside the prompt, the only one
        ({"marked": [C], "added": [C, B]}, (C,)),  # « Ouvrir dans le Lab » says it is a start
        ({"dropped": [A, B]}, ()),  # nothing says which
        ({"dropped": [A, B], "ends": True}, (A, B)),
        ({"dropped": [A, B, C], "ends": True}, ()),
        ({"brought": [A]}, (A,)),
        ({"brought": [A], "mentions": True}, ()),  # images of the exploration, not of this video
        ({"brought": [A, B]}, ()),
        ({}, ()),
    ],
)
def test_the_one_image_placed_starts_the_video(
    placed: dict[str, object], starts: tuple[UUID, ...]
) -> None:
    assert frames_of(None, **placed) == starts  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("chosen", "starts"),
    [("none", ()), (B, (B,)), (C, (A,))],  # C is no longer there: as if nothing was said
)
def test_what_the_person_says_wins(chosen: FirstFrame, starts: tuple[UUID, ...]) -> None:
    assert frames_of(chosen, dropped=[A], added=[B]) == starts


def ref(asset_id: UUID, role: RefRole) -> SpecReference:
    item = ReferenceItem(
        asset_id=asset_id, sha256="0" * 64, media="image", role=role, label="x", reason="x"
    )
    return SpecReference(item=item, source="manual", scope="temporary")


def test_only_the_frames_are_key_images_and_they_go_first() -> None:
    sent = [ref(A, RefRole.IDENTITY), ref(B, RefRole.KEYFRAME), ref(C, RefRole.STYLE)]
    told = with_frames(sent, [C])
    assert [(r.item.asset_id, r.item.role) for r in told] == [
        (C, RefRole.KEYFRAME),
        (A, RefRole.IDENTITY),
        (B, RefRole.STYLE),  # an inspiration
    ]
