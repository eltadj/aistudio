"""How a repair becomes a whole clip again (docs/plan.md 15; ticket M6-06, ADR 0016).

    splice   a shot made again, in the place of the one it replaces
    join     the beginning that was good, then the end made again from its last image
    dub      a line said again, over the same images

Kept on the take (`takes.recipe`) with the clip it starts from, so that the clip can be put
together again and its story told.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from studio_core.ir.base import IRModel
from studio_core.media import MediaTools
from studio_core.post.render import Renderer


class Recipe(IRModel):
    kind: Literal["splice", "join", "dub"]
    source: UUID  # the clip repaired; for a join, its beginning alone
    start_s: float = Field(default=0, ge=0)  # splice, dub: the stretch that changes
    end_s: float = Field(default=0, ge=0)
    tempo: float = Field(default=1, ge=1)  # dub: a line may be said this much faster to fit
    details: dict[str, Any] = {}

    async def make(self, renderer: Renderer, *, made: Path, source: Path, dst: Path) -> Path:
        media = renderer.media
        total = await seconds_of(media, source)
        if self.kind == "join":
            length = await seconds_of(media, made)
            return await renderer.assemble([(source, 0, total), (made, 0, length)], dst)
        if self.kind == "splice":
            parts = [
                (source, 0.0, self.start_s),
                (made, 0.0, self.end_s - self.start_s),
                (source, self.end_s, total),
            ]
            parts = [p for p in parts if p[2] - p[1] > 0.02]
            like = next((n for n, p in enumerate(parts) if p[0] == source), 0)
            return await renderer.assemble(parts, dst, like=like)
        return await self._dub(renderer, made, source, dst, total)

    async def _dub(
        self, renderer: Renderer, made: Path, source: Path, dst: Path, total: float
    ) -> Path:
        """The line in its place. A longer one is said a little faster, then may run over the
        silence that follows."""
        media = renderer.media
        spoken = await seconds_of(media, made)
        room = self.end_s - self.start_s
        said = made
        if spoken > room and self.tempo > 1:
            faster = min(self.tempo, spoken / room)
            said = dst.with_name("faster.wav")
            await media.ffmpeg("-i", str(made), "-af", f"atempo={faster:.4f}", str(said))
            spoken /= faster
        until = min(max(self.end_s, self.start_s + spoken), total)
        return await renderer.dub(source, [(said, self.start_s, until)], dst)


async def seconds_of(media: MediaTools, path: Path) -> float:
    return ((await media.probe(path)).duration_ms or 0) / 1000


__all__ = ["Recipe", "seconds_of"]
