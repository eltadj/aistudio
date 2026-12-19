"""M2-02: reading ffprobe JSON."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from studio_core.errors import MediaError
from studio_core.media import parse_probe


def video(**extra: Any) -> dict[str, Any]:
    return {
        "codec_type": "video",
        "codec_name": "h264",
        "width": 720,
        "height": 1280,
        "r_frame_rate": "24/1",
        "avg_frame_rate": "24/1",
        "duration": "5.000000",
        **extra,
    }


def audio(**extra: Any) -> dict[str, Any]:
    return {
        "codec_type": "audio",
        "codec_name": "aac",
        "sample_rate": "48000",
        "channels": 2,
        "duration": "5.021333",
        **extra,
    }


def test_vertical_clip_with_sound() -> None:
    info = parse_probe(
        {
            "streams": [video(), audio()],
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "5.021333"},
        }
    )
    assert (info.width, info.height, info.duration_ms, info.fps) == (720, 1280, 5021, Decimal("24"))
    assert info.has_video and info.has_audio and not info.is_still
    assert info.to_meta() == {
        "format": "mov,mp4,m4a,3gp,3g2,mj2",
        "video_codec": "h264",
        "audio": {"codec": "aac", "sample_rate": 48000, "channels": 2},
    }


def test_ntsc_rate_is_rounded_to_three_decimals() -> None:
    info = parse_probe(
        {"streams": [video(avg_frame_rate="24000/1001")], "format": {"duration": "1"}}
    )
    assert info.fps == Decimal("23.976")


def test_unknown_average_rate_falls_back_to_the_base_rate() -> None:
    info = parse_probe(
        {"streams": [video(avg_frame_rate="0/0", r_frame_rate="30/1")], "format": {}}
    )
    assert info.fps == Decimal("30")
    assert info.duration_ms == 5000  # from the stream when the container has none


def test_still_picture_has_no_duration_and_no_fps() -> None:
    png = {
        "codec_type": "video",
        "codec_name": "png",
        "width": 1024,
        "height": 1536,
        "r_frame_rate": "25/1",
        "avg_frame_rate": "25/1",
    }
    info = parse_probe({"streams": [png], "format": {"format_name": "png_pipe"}})
    assert (info.width, info.height, info.duration_ms, info.fps) == (1024, 1536, None, None)
    assert info.is_still


@pytest.mark.parametrize(
    "rotated",
    [
        video(side_data_list=[{"side_data_type": "Display Matrix", "rotation": -90}]),
        video(tags={"rotate": "90"}),
    ],
)
def test_rotation_gives_displayed_dimensions(rotated: dict[str, Any]) -> None:
    rotated = {**rotated, "width": 1920, "height": 1080}
    info = parse_probe({"streams": [rotated], "format": {"duration": "2"}})
    assert (info.width, info.height) == (1080, 1920)
    assert info.rotation in (90, 270)


def test_audio_only() -> None:
    info = parse_probe({"streams": [audio()], "format": {"format_name": "wav", "duration": "3.5"}})
    assert (info.width, info.height, info.fps, info.duration_ms) == (None, None, None, 3500)
    assert not info.has_video


def test_cover_art_is_not_a_picture_stream() -> None:
    cover = video(codec_name="mjpeg", disposition={"attached_pic": 1})
    info = parse_probe({"streams": [audio(), cover], "format": {"duration": "180"}})
    assert not info.has_video and info.width is None


def test_no_stream_is_an_error() -> None:
    with pytest.raises(MediaError):
        parse_probe({"streams": [{"codec_type": "data"}], "format": {}})
