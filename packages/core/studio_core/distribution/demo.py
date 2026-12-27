"""A published episode without the hour it takes to make one, for the tests and the development
routes: its files are small real videos, each stored and read like those of an export."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from studio_core.config import MediaConfig
from studio_core.db import models
from studio_core.media import MediaTools
from studio_core.production.state import Release

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

MEDIA = MediaTools(MediaConfig())


async def film(
    dst: Path, *, size: str = "270x480", seconds: float = 3, second: str = "blue"
) -> Path:
    """A red film that turns `second` half-way, a yellow square in its top left corner, a tone."""
    half = seconds / 2
    await MEDIA.ffmpeg(
        *("-f", "lavfi", "-i", f"color=red:s={size}:r=24:d={half}"),
        *("-f", "lavfi", "-i", f"color={second}:s={size}:r=24:d={half}"),
        *("-f", "lavfi", "-i", f"sine=440:r=48000:d={seconds}"),
        "-filter_complex",
        "[0:v][1:v]concat=n=2:v=1,drawbox=w=60:h=60:color=yellow:t=fill,format=yuv420p[v]",
        *("-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast"),
        *("-c:a", "aac", "-shortest", "-metadata", f"comment={uuid.uuid4()}"),  # no two alike
        *("-movflags", "+faststart", str(dst)),
    )
    return dst


async def released(
    deps: StudioDeps,
    tmp: Path,
    *,
    universe_id: uuid.UUID | None = None,
    number: int = 1,
    status: str = "published",
    size: str = "270x480",
    seconds: float = 3,
    title: str = "Le phare s’éteint",
) -> uuid.UUID:
    """An episode and its exported files; `direct` and `clean` are not the same video."""
    files: dict[str, uuid.UUID] = {}
    for key, second in (("direct", "blue"), ("clean", "green")):
        path = await film(tmp / f"{number}-{key}.mp4", size=size, seconds=seconds, second=second)
        async with deps.db.session() as s:
            stored = await deps.assets(s).put(path.read_bytes(), mime="video/mp4")
            files[key] = stored.asset.id
    async with deps.db.session() as s:
        if universe_id is None:
            universe = models.Universe(slug=f"u-{uuid.uuid4().hex[:8]}", name="Le Phare")
            s.add(universe)
            await s.flush()
            universe_id = universe.id
        series = models.Series(universe_id=universe_id, slug=f"s-{uuid.uuid4().hex[:8]}", name="S")
        s.add(series)
        await s.flush()
        episode = models.Episode(
            series_id=series.id,
            number=number,
            title=title,
            branch=f"ep{number:02d}",
            status=status,
            published_at=datetime.now(UTC) if status == "published" else None,
            build={
                "release": Release(montage=files["direct"], files=files).model_dump(mode="json")
            },
        )
        s.add(episode)
        await s.flush()
        return episode.id
