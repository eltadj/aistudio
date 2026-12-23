"""M8-03 and M6-04: what is said in a clip, and when. fal's Scribe is checked against the schema
fal publishes, on recorded answers; the fakes hear what a fake clip says it holds."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from studio_core.config import MediaConfig, load_qc_config
from studio_core.errors import ConfigError, ProviderError
from studio_core.media import MediaTools
from studio_core.media.synth import tone_wav
from studio_core.perception.speech import (
    FakeTranscriber,
    FalTranscriber,
    Heard,
    Word,
    dump_words,
    load_words,
    speech_spans,
)
from studio_core.providers.base import JobState
from studio_core.providers.fake import spoken_lines
from studio_core.providers.pricing import load_prices
from studio_core.providers.registry import load_capabilities
from tests.factories import resolve, spec

CONFIG = Path(__file__).resolve().parents[2] / "config"
SPEECH = load_qc_config(CONFIG).speech
MEDIA = MediaTools(MediaConfig())
URL = "https://media.example/sound.m4a?signature=abc"
PROMPT = "\n".join(
    [
        "Shot 1, 0-4s: medium shot, static camera. Gus rolls to the tub.",
        "Shot 2, 4-8s: medium shot, static camera. Mira lifts a red sock.",
        'Mira, softly: "[warmly] Ma chaussette, enfin !"',
        'Gus: "Bip."',
    ]
)
HEARD = {
    "text": "Ma chaussette !",
    "words": [
        {"text": "Ma", "start": 4.2, "end": 4.4, "type": "word", "speaker_id": "speaker_0"},
        {"text": " ", "start": 4.4, "end": 4.5, "type": "spacing", "speaker_id": "speaker_0"},
        {"text": "chaussette", "start": 4.5, "end": 5.1, "type": "word", "speaker_id": "speaker_0"},
        {"text": "!", "start": None, "end": None, "type": "word", "speaker_id": None},
    ],
}


def fal(answer: httpx.Response | Exception, asked: list[Any]) -> FalTranscriber:
    async def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        asked.append((request.url.path, request.headers["authorization"], body))
        if isinstance(answer, Exception):
            raise answer
        return answer

    return FalTranscriber(
        SPEECH,
        load_prices(CONFIG),
        api_key="test-key-not-a-secret",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )


async def test_scribe_gives_each_word_its_time(tmp_path: Path) -> None:
    asked: list[Any] = []
    ear = fal(httpx.Response(200, json=HEARD, headers={"x-fal-request-id": "r-1"}), asked)
    request = ear.request(URL)
    words = [Word("Ma", 4.2, 4.4, "speaker_0"), Word("chaussette", 4.5, 5.1, "speaker_0")]
    assert await ear.words(tmp_path / "unused", request) == Heard(words, "r-1")
    [(path, key, body)] = asked
    assert path == "/fal-ai/elevenlabs/speech-to-text/scribe-v2"
    assert key == "Key test-key-not-a-secret"
    assert body == {"audio_url": URL, "tag_audio_events": False, "diarize": True}
    assert ear.price(30) == Decimal("0.004")  # 0.008 $ a minute


@pytest.mark.parametrize(
    ("answer", "again"),
    [
        (httpx.Response(503, text="busy"), True),
        (httpx.ConnectError("no route"), True),
        (httpx.Response(422, json={"detail": "The audio is empty."}), False),
        (httpx.Response(200, json={"text": "no words"}), False),
    ],
)
async def test_what_goes_wrong_says_whether_to_ask_again(
    answer: httpx.Response | Exception, again: bool, tmp_path: Path
) -> None:
    ear = fal(answer, [])
    with pytest.raises(ProviderError) as failed:
        await ear.words(tmp_path / "unused", ear.request(URL))
    assert bool(failed.value.retryable) is again


def test_a_key_is_needed() -> None:
    with pytest.raises(ConfigError, match="FAL_KEY"):
        FalTranscriber(SPEECH, load_prices(CONFIG), api_key=None)


def test_the_lines_of_a_prompt() -> None:
    lines = spoken_lines(PROMPT)
    assert [(x["speaker"], x["text"]) for x in lines] == [
        ("Mira", "Ma chaussette, enfin !"),
        ("Gus", "Bip."),
    ]
    first, second = lines
    assert 4 < float(str(first["start"])) < float(str(first["end"])) < float(str(second["start"]))
    assert float(str(second["end"])) <= 8
    assert spoken_lines("A cat, sitting. It says: nothing") == []


async def test_a_fake_clip_is_heard_through_its_sound(tmp_path: Path) -> None:
    backend = load_capabilities(CONFIG).build("fake.video", polls_until_done=1)
    asked = spec(prompt=PROMPT, images=0, params={"duration": 8, "ratio": "9:16"})
    handle = await backend.submit(backend.build(asked, resolve(asked)))
    while (await backend.poll(handle)).state is not JobState.COMPLETED:
        pass
    clip = await backend.download(handle, tmp_path / "clip.mp4")
    sound = tmp_path / "sound.m4a"
    await MEDIA.transcode_audio(clip, sound)
    ear = FakeTranscriber(MEDIA)
    words = (await ear.words(sound, ear.request(URL))).words
    assert [w.text for w in words] == ["Ma", "chaussette,", "enfin", "!", "Bip."]
    assert {w.speaker for w in words} == {"Mira", "Gus"} and words[0].start_s >= 4
    assert load_words(dump_words(words)) == words


async def test_without_any_model_the_silences_say_when_somebody_speaks(tmp_path: Path) -> None:
    speech = tmp_path / "speech.wav"
    speech.write_bytes(tone_wav(1.0, frequency=440))
    clip = tmp_path / "clip.wav"
    await MEDIA.ffmpeg("-i", str(speech), "-af", "adelay=1000:all=1,apad=pad_dur=1", str(clip))
    quiet = await MEDIA.silences(clip, under_db=SPEECH.silence_db, at_least_s=SPEECH.silence_s)
    [(start, end)] = speech_spans(quiet, 3.0)
    assert start == pytest.approx(1.0, abs=0.05) and end == pytest.approx(2.0, abs=0.05)
    assert speech_spans([], 2.0) == [(0.0, 2.0)] and speech_spans([(0.0, 2.0)], 2.0) == []
