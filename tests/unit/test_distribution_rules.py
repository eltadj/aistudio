"""D-01, D-02: what each network takes, said before anything is sent."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from studio_core.config import load_distribution_config
from studio_core.distribution.base import Account, Network
from studio_core.distribution.publishers import Publishers
from studio_core.distribution.rules import format_of, refusals, spoken, units
from studio_core.errors import ConfigError
from tests.unit.test_distribution_contract import CONFIG, facts, post_for


def account(network: Network, **changes: object) -> Account:
    base = {"network": network, "external_id": f"id-{network}", "name": "Le Phare"}
    return Account.model_validate({**base, **changes})


def codes(network: Network, **changes: object) -> list[str]:
    who = account(network)
    return [r.code for r in refusals(post_for(who, **changes), who, CONFIG)]


@pytest.mark.parametrize("network", list(CONFIG.networks))
def test_an_episode_of_45_seconds_passes_everywhere(network: Network) -> None:
    assert codes(network) == []


@pytest.mark.parametrize(
    ("network", "file", "format_"),
    [
        ("youtube", facts(), "short"),
        ("youtube", facts(width=1920, height=1080), "video"),  # horizontal: never a Short
        ("youtube", facts(seconds=240), "video"),
        ("facebook", facts(), "reel"),
        ("facebook", facts(seconds=95), "video"),  # past 90 s, a video of the Page
        ("facebook", facts(width=1920, height=1080), "video"),
        ("instagram", facts(width=1920, height=1080), "reel"),
        ("x", facts(), "video"),
    ],
)
def test_what_a_network_makes_of_a_file(network: Network, file: object, format_: str) -> None:
    assert format_of(CONFIG.networks[network], file) == format_  # type: ignore[arg-type]


def test_a_file_a_network_does_not_take() -> None:
    assert codes("tiktok", file=facts(seconds=2)) == ["too_short"]
    assert codes("instagram", file=facts(bytes=400_000_000)) == ["too_heavy"]
    assert codes("x", file=facts(video_codec="hevc", audio_codec="opus")) == ["codec", "codec"]
    assert codes("x", file=facts(container="webm")) == ["container"]
    assert codes("facebook", file=facts(seconds=95), format="reel") == ["too_long"]


def test_a_long_film_asks_for_a_verified_channel() -> None:
    long = facts(seconds=1000)
    who = account("youtube")
    said = refusals(post_for(who, file=long, format="video"), who, CONFIG)
    assert [r.code for r in said] == ["too_long"] and "vérifier" in said[0].message
    who = account("youtube", long_videos=True)
    assert refusals(post_for(who, file=long, format="video"), who, CONFIG) == []


def test_the_words() -> None:
    assert codes("youtube", title=" ") == ["no_title"]
    assert codes("youtube", title="a" * 101) == ["long_title"]
    assert codes("youtube", title="Le <phare>") == ["forbidden"]
    assert codes("x", text="a" * 281) == ["long_text"]
    assert codes("x", text="🌊" * 141) == ["long_text"]  # an emoji counts twice
    assert codes("x", text="🌊" * 140) == []
    assert codes("youtube", tags=("a" * 501,)) == ["long_tags"]


def test_what_only_a_person_answers() -> None:
    assert codes("youtube", made_for_kids=None) == ["kids"]
    assert codes("tiktok", made_for_kids=None) == []
    assert codes("tiktok", visibility="private") == ["visibility"]
    assert codes("facebook", visibility="draft") == []


def test_an_account_that_is_no_longer_there() -> None:
    who = account("youtube", state="reconnect")
    said = refusals(post_for(who), who, CONFIG)
    assert [(r.code, r.field) for r in said] == [("access", "account")]


def test_words_for_people() -> None:
    assert [spoken(s) for s in (45, 0.5, 90, 180, 5400, 7200)] == [
        "45 s",
        "0,5 s",
        "1 min 30",
        "3 min",
        "1 h 30",
        "2 h",
    ]
    assert units("é🌊") == 3


def test_a_service_without_a_key_is_not_ready() -> None:
    nobody = Publishers(CONFIG)
    assert not nobody.ready("zernio")
    with pytest.raises(ConfigError):
        nobody.open("zernio")


def test_a_network_served_by_nobody_is_refused(tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[2] / "config" / "distribution.yaml"
    data = yaml.safe_load(source.read_text())
    data["networks"]["x"]["provider"] = "nobody"
    (tmp_path / "distribution.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError, match="nobody"):
        load_distribution_config(tmp_path)
