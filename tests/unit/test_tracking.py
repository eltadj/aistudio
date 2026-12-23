"""M6-02: the figures a GPU found on a few images, followed along the clip."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import modal
import pytest

from studio_core.config import load_qc_config
from studio_core.errors import ProviderError, ProviderUnavailable
from studio_core.perception.cuts import ShotWindow
from studio_core.perception.identity import Person, Sought, read_identity
from studio_core.perception.tracking import Box, Figure, ModalTracker, SeenFrame, follow, overlap
from tests.conftest import ROOT

QC = load_qc_config(ROOT / "config")
GIRL, CAT = [1.0, 0.0], [0.0, 1.0]
MIRA = Person(uuid.uuid4(), "mira", "a girl in a raincoat", GIRL)
GUS = Person(uuid.uuid4(), "gus", "a round cat", CAT)
SOUGHT: list[Sought] = [MIRA, GUS]


def box(x: float) -> Box:
    return (x - 0.1, 0.2, 0.2, 0.6)


def figure(x: float, vector: list[float], sought: int, score: float = 0.8) -> Figure:
    return Figure(box=box(x), score=score, sought=sought, vector=vector)


def test_overlap() -> None:
    assert overlap(box(0.5), box(0.5)) == pytest.approx(1)
    assert overlap(box(0.2), box(0.8)) == 0
    assert overlap(box(0.5), box(0.6)) == pytest.approx(1 / 3)


def test_figures_are_followed_while_they_move() -> None:
    frames = [
        SeenFrame(
            at_s=k / 2, figures=[figure(0.2 + 0.03 * k, GIRL, 0), figure(0.8 - 0.02 * k, CAT, 1)]
        )
        for k in range(8)
    ]
    mira, gus = sorted(follow(frames, SOUGHT, QC.tracker), key=lambda t: t.looks[0].box[0])
    assert (mira.sought, gus.sought) == (MIRA.entity_id, GUS.entity_id)
    assert len(mira.looks) == len(gus.looks) == 8 and mira.confidence == 0.8
    assert mira.looks[-1].centre_x == pytest.approx(0.41)


def test_one_figure_found_twice_is_one_and_a_flash_is_nobody() -> None:
    frames = [
        SeenFrame(at_s=k / 2, figures=[figure(0.3, GIRL, 0, 0.9), figure(0.31, GIRL, 1, 0.4)])
        for k in range(6)
    ]
    frames[3] = frames[3].model_copy(
        update={"figures": [*frames[3].figures, figure(0.8, CAT, 1)]}  # one image only
    )
    [track] = follow(frames, SOUGHT, QC.tracker)
    assert len(track.looks) == 6 and track.sought is None  # both descriptions fit it


def test_somebody_who_leaves_and_comes_back_is_followed_again() -> None:
    there = [0, 1, 2, 8, 9, 10]
    frames = [
        SeenFrame(at_s=k / 2, figures=[figure(0.3, GIRL, 0)] if k in there else [])
        for k in range(11)
    ]
    assert [len(t.looks) for t in follow(frames, SOUGHT, QC.tracker)] == [3, 3]


def test_a_clip_whose_characters_trade_faces_is_a_swap() -> None:
    """Acceptance M6-02, from what the GPU answers to the defect."""
    frames = [
        SeenFrame(
            at_s=k / 2,
            figures=[
                figure(0.3, GIRL if k < 6 else CAT, 0),
                figure(0.7, CAT if k < 6 else GIRL, 1),
            ],
        )
        for k in range(12)
    ]
    tracks = follow(frames, SOUGHT, QC.tracker)
    windows = [ShotWindow("sh1", 0.0, 6.0, True)]
    found = read_identity(tracks, windows, {"sh1": [MIRA, GUS]}, QC.identity).findings
    assert "ID_SWAP" in {f.code for f in found}


# ---------------------------------------------------------------- the service
class Remote:
    """Stands in for `modal.Cls.from_name(...)()`."""

    def __init__(self, answer: Any) -> None:
        self.asked: tuple[Any, ...] = ()
        remote = self

        class Method:
            class remote:  # noqa: N801 - mirrors Modal's `.remote.aio`
                @staticmethod
                async def aio(*args: Any) -> Any:
                    remote.asked = args
                    if isinstance(answer, Exception):
                        raise answer
                    return answer

        self.figures = Method


def tracker(monkeypatch: pytest.MonkeyPatch, answer: Any) -> tuple[ModalTracker, Remote]:
    remote = Remote(answer)
    monkeypatch.setattr(modal.Cls, "from_name", staticmethod(lambda *a, **k: lambda: remote))
    return ModalTracker(QC.tracker), remote


async def test_a_clip_is_sent_with_who_to_look_for(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"film")
    figures = [{"box": box(0.3), "score": 0.9, "sought": 0, "vector": GIRL}]
    frames = [{"at_s": k / 2, "figures": figures} for k in range(4)]
    service, remote = tracker(monkeypatch, frames)
    [track] = await service.tracks(clip, SOUGHT)
    assert (track.sought, len(track.looks)) == (MIRA.entity_id, 4)
    assert remote.asked == (b"film", ["a girl in a raincoat", "a round cat"], 2, 0.3)
    assert service.price(10) == pytest.approx(0.006)


@pytest.mark.parametrize(
    ("answer", "error", "says"),
    [
        (modal.exception.NotFoundError("no app"), ProviderError, "track.py"),
        (modal.exception.AuthError("no"), ProviderError, "credentials"),
        (modal.exception.InternalError("boom"), ProviderUnavailable, "boom"),
        ([{"figures": 3}], ProviderError, "something else"),
    ],
)
async def test_what_goes_wrong_is_said(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answer: Any,
    error: type[Exception],
    says: str,
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"film")
    service, _ = tracker(monkeypatch, answer)
    with pytest.raises(error, match=says):
        await service.tracks(clip, SOUGHT)
