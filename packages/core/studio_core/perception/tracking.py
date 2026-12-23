"""The figures of a clip, followed from image to image (docs/plan.md 15; ticket M6-02).

A GPU service finds them on a few images a second (`infra/modal/track.py`); `follow` links what
it found: the same place, or nearly, from one image to the next is the same figure, whatever it
looks like, since a figure that changes its face on the way is just what is looked for.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import fmean
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from studio_core.config import TrackerConfig
from studio_core.errors import ProviderError, ProviderUnavailable
from studio_core.perception.identity import Look, Sought, Track

Box = tuple[float, float, float, float]


class Figure(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    box: Box  # x, y, w, h, as parts of the image
    score: float = Field(ge=0, le=1)
    sought: int = Field(ge=0)  # which description found it
    vector: list[float] = Field(min_length=1)


class SeenFrame(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    at_s: float = Field(ge=0)
    figures: list[Figure]


def overlap(a: Box, b: Box) -> float:
    """The part two boxes share (intersection over union)."""
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    both = w * h
    return both / (a[2] * a[3] + b[2] * b[3] - both)


@dataclass
class _Following:
    seen: list[tuple[float, Figure]] = field(default_factory=list)
    names: Counter[int] = field(default_factory=Counter)

    @property
    def last(self) -> tuple[float, Figure]:
        return self.seen[-1]


def _one_each(figures: Sequence[Figure], same: float) -> list[tuple[Figure, set[int]]]:
    """A figure found by two descriptions is one figure, the surest of its boxes."""
    kept: list[tuple[Figure, set[int]]] = []
    for f in sorted(figures, key=lambda x: -x.score):
        twin = next((k for k in kept if overlap(k[0].box, f.box) >= same), None)
        if twin is None:
            kept.append((f, {f.sought}))
        else:
            twin[1].add(f.sought)
    return kept


def follow(
    frames: Sequence[SeenFrame], sought: Sequence[Sought], config: TrackerConfig
) -> list[Track]:
    """The figures over time. One seen on too few images is a mistake of the detector."""
    under_way: list[_Following] = []
    for frame in sorted(frames, key=lambda f: f.at_s):
        found = _one_each(frame.figures, config.same_figure)
        pairs = sorted(
            (
                (overlap(t.last[1].box, f.box), n, m)
                for n, t in enumerate(under_way)
                if frame.at_s - t.last[0] <= config.lost_after_s
                for m, (f, _) in enumerate(found)
            ),
            reverse=True,
        )
        followed: set[int] = set()
        taken: set[int] = set()
        for shared, n, m in pairs:
            if shared < config.min_overlap or n in followed or m in taken:
                continue
            followed.add(n)
            taken.add(m)
            under_way[n].seen.append((frame.at_s, found[m][0]))
            under_way[n].names.update(found[m][1])
        for m, (f, names) in enumerate(found):
            if m not in taken:
                under_way.append(_Following([(frame.at_s, f)], Counter(names)))
    return [
        Track(
            n,
            [Look(at, f.box, f.vector) for at, f in t.seen],
            round(fmean(f.score for _, f in t.seen), 3),
            _named(t, sought),
        )
        for n, t in enumerate(under_way, start=1)
        if len(t.seen) >= config.min_looks
    ]


def _named(t: _Following, sought: Sequence[Sought]) -> Any:
    """Whose description it answers, when it answers one more than the others."""
    best = t.names.most_common(2)
    if len(best) == 2 and best[0][1] == best[1][1]:
        return None
    return sought[best[0][0]].entity_id if best[0][0] < len(sought) else None


class ModalTracker:
    """Grounding DINO and DINOv2 on Modal."""

    def __init__(
        self,
        config: TrackerConfig,
        *,
        token_id: str | None = None,
        token_secret: str | None = None,
    ) -> None:
        self.config = config
        self.model = config.model
        self._credentials = (token_id, token_secret) if token_id and token_secret else None
        self._remote: Any = None

    def price(self, seconds: float) -> float:
        return round(self.config.usd_per_clip_s * seconds, 6)

    def _figures(self) -> Any:
        if self._remote is None:
            import modal

            client = (
                modal.Client.from_credentials(*self._credentials) if self._credentials else None
            )
            app, name = self.config.modal_app, self.config.modal_class
            self._remote = modal.Cls.from_name(app, name, client=client)()
        return self._remote.figures

    async def tracks(self, clip: Path, sought: Sequence[Sought]) -> list[Track]:
        import modal.exception

        c = self.config
        data = await asyncio.to_thread(clip.read_bytes)
        words = [s.words for s in sought]
        try:
            answer = await asyncio.wait_for(
                self._figures().remote.aio(data, words, c.per_s, c.min_score), c.timeout_s
            )
        except TimeoutError:
            raise ProviderUnavailable(
                f"tracking timed out after {c.timeout_s:.0f}s", provider="modal", retryable=True
            ) from None
        except modal.exception.NotFoundError as exc:
            raise ProviderError(
                f"{c.modal_app}/{c.modal_class} is not deployed "
                "(modal deploy infra/modal/track.py)",
                provider="modal",
            ) from exc
        except modal.exception.AuthError as exc:
            raise ProviderError("Modal refused the credentials", provider="modal") from exc
        except modal.exception.Error as exc:
            raise ProviderUnavailable(f"Modal: {exc}", provider="modal", retryable=True) from exc
        try:
            frames = [SeenFrame.model_validate(f) for f in answer]
        except (TypeError, ValidationError) as exc:
            raise ProviderError("the tracker answered something else", provider="modal") from exc
        return follow(frames, sought, c)


__all__ = ["Box", "Figure", "ModalTracker", "SeenFrame", "follow", "overlap"]
