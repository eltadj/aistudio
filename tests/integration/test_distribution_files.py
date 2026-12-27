"""D-02: the exact files an episode can send, its 16:9 version and its thumbnail."""

from __future__ import annotations

from pathlib import Path

import pytest

from services.worker.main import studio_deps
from studio_core.assets import ObjectStore
from studio_core.buildgraph import Node
from studio_core.db.session import Database
from studio_core.deps import StudioDeps
from studio_core.distribution.files import facts, wide_node, widen
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.media import MediaTools
from studio_core.production.script import episode_row
from tests.integration.conftest import make_settings
from tests.released import MEDIA, film, released

pytestmark = pytest.mark.integration


@pytest.fixture
def deps(db: Database, migrated_url: str, object_store: ObjectStore) -> StudioDeps:
    return studio_deps(make_settings(migrated_url), db, object_store)


async def pixel(media: MediaTools, src: Path, x: int, y: int, at_s: float) -> tuple[int, int, int]:
    raw = await media.ffmpeg(
        *("-ss", str(at_s), "-i", str(src), "-frames:v", "1", "-vf", f"crop=2:2:{x}:{y}"),
        *("-pix_fmt", "rgb24", "-f", "rawvideo", "-"),
    )
    return raw[0], raw[1], raw[2]


async def test_the_whole_image_on_itself(tmp_path: Path, deps: StudioDeps) -> None:
    assert deps.publishers is not None
    config = deps.publishers.config.files.wide
    src = await film(tmp_path / "film.mp4")
    dst = await widen(MEDIA, config, src, tmp_path / "wide.mp4")
    before, after = await MEDIA.probe(src), await MEDIA.probe(dst)
    assert (after.width, after.height) == (1920, 1080)
    assert after.duration_ms == pytest.approx(before.duration_ms, abs=60)
    assert (after.video_codec, after.audio_codec) == ("h264", "aac")
    # Nothing is cut: the yellow corner of the film is there, 607 px wide in the middle.
    left = (1920 - 608) // 2
    r, g, b = await pixel(MEDIA, dst, left + 20, 20, 0.5)
    assert r > 200 and g > 200 and b < 90
    r, g, b = await pixel(MEDIA, dst, 960, 1070, 0.5)
    assert r > 200 and g < 60
    # Around it, the film again, darker: never black bars.
    r, g, b = await pixel(MEDIA, dst, 60, 900, 0.5)
    assert 60 < r < 200 and g < 60 and b < 60


async def test_what_an_episode_can_send(tmp_path: Path, deps: StudioDeps) -> None:
    episode_id = await released(deps, tmp_path)
    files = deps.episode_files()
    async with deps.db.session() as s:
        episode = (await episode_row(s, episode_id)).episode
        found = await files.of(s, episode)
        assert [(f.key, f.asset is not None) for f in found] == [
            ("direct", True),
            ("clean", True),
            ("wide", False),
        ]
        direct = facts(await files.one(s, episode, "direct"))
        assert (direct.shape, direct.container, direct.video_codec) == ("vertical", "mp4", "h264")
        assert direct.audio_codec == "aac" and direct.seconds == pytest.approx(3, abs=0.1)
        with pytest.raises(InvalidStateTransition, match="16:9"):
            await files.one(s, episode, "wide")
        with pytest.raises(NotFound):
            await files.one(s, episode, "moment")

    made = await files.make_wide(episode_id)
    assert await files.make_wide(episode_id) == made  # made once
    async with deps.db.session() as s:
        episode = (await episode_row(s, episode_id)).episode
        wide = await files.one(s, episode, "wide")
        assert wide.id == made and facts(wide).shape == "horizontal"
        assert wide.meta["filename"] == "ep01-16x9.mp4"


async def test_only_a_published_episode_sends_anything(tmp_path: Path, deps: StudioDeps) -> None:
    waiting = await released(deps, tmp_path, status="final_review")
    async with deps.db.session() as s:
        episode = (await episode_row(s, waiting)).episode
        assert await deps.episode_files().of(s, episode) == []
        with pytest.raises(InvalidStateTransition):
            await deps.episode_files().one(s, episode, "direct")


async def test_a_horizontal_episode_needs_no_other_version(
    tmp_path: Path, deps: StudioDeps
) -> None:
    episode_id = await released(deps, tmp_path, size="480x270")
    async with deps.db.session() as s:
        episode = (await episode_row(s, episode_id)).episode
        assert [f.key for f in await deps.episode_files().of(s, episode)] == ["direct", "clean"]
    with pytest.raises(InvalidStateTransition):
        await deps.episode_files().make_wide(episode_id)


async def test_the_thumbnail_is_a_moment_of_the_file_that_leaves(
    tmp_path: Path, deps: StudioDeps
) -> None:
    episode_id = await released(deps, tmp_path)
    files = deps.episode_files()
    async with deps.db.session() as s:
        episode = (await episode_row(s, episode_id)).episode
        video = await files.one(s, episode, "direct")
        early, late = await files.moment(s, video, 0.5), await files.moment(s, video, 2.5)
        assert early.mime == "image/jpeg" and (early.width, early.height) == (270, 480)
        assert early.meta["moment_of"] == str(video.id)
        with pytest.raises(InvalidInput):
            await files.moment(s, video, 60)
        keys = [early.storage_key, late.storage_key]
    colours = []
    for n, key in enumerate(keys):
        image = tmp_path / f"{n}.jpg"
        await deps.store.download(key, image)
        raw = await MEDIA.raster(image, 1, 1)
        colours.append("red" if raw[0] > raw[2] else "blue")
    assert colours == ["red", "blue"]


async def test_a_jpeg_is_a_picture(tmp_path: Path) -> None:
    """Read as a film of 40 ms, it had no thumbnail."""
    moment = await MEDIA.still(
        await film(tmp_path / "film.mp4"), tmp_path / "moment.jpg", at_s=2, side_px=1920
    )
    info = await MEDIA.probe(moment)
    assert info.is_still and (info.width, info.height) == (270, 480)
    await MEDIA.thumbnail(moment, tmp_path / "small.jpg", info)
    assert (tmp_path / "small.jpg").stat().st_size > 0


def test_the_wide_version_is_named_by_what_it_is_made_of(deps: StudioDeps) -> None:
    assert deps.publishers is not None
    config = deps.publishers.config.files.wide
    one: Node = wide_node("a" * 64, config)
    assert one.key != wide_node("b" * 64, config).key
    assert one.key != wide_node("a" * 64, config.model_copy(update={"blur": 10})).key
