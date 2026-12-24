"""The same shot made in several ways, to choose how the characters speak (ADR 0022, ST-43).
By hand only: paid.

    uv run python scripts/compare_dialogue.py --dry-run                     # the prices
    uv run python scripts/compare_dialogue.py --shot close --image a.png    # asks, then pays
    uv run python scripts/compare_dialogue.py --shot close --image a.png --step drawn
    uv run python scripts/compare_dialogue.py --shot desk --image a.png --ways witness,convert
    uv run python scripts/compare_dialogue.py --shot close --image a.png --fake  # for free

The ways are in config/evals/dialogue.yaml. Each paid call is reserved through BudgetGuard, its
request written to disk before it is sent, its result downloaded and stored at once. What is
already made is kept in the output folder: run again after a failure, only the rest is paid.
It ends with a page (`report/index.html`) that hides which way made which clip until the marks are
given. Needs FAL_KEY, FFmpeg and the local stack.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import re
import secrets
import shutil
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import httpx
from _smoke import MIME, Smoke

from studio_core.errors import BudgetExceeded, ConfigError, InvalidInput, ProviderError, StudioError
from studio_core.media import MediaTools
from studio_core.perception.dialogue import Line, compare
from studio_core.perception.dialogue_set import SOURCE, DialogueSet, fill, load_dialogue_set, pick
from studio_core.perception.speech import Word
from studio_core.providers.base import output_size
from studio_core.providers.fal_muse import FalBackend
from studio_core.providers.fal_schema import input_problems

SUFFIX = {"image": ".png", "audio": ".mp3", "video": ".mp4", "words": ".json"}
TYPES = {**MIME, ".mp3": "audio/mpeg", ".wav": "audio/wav", ".mp4": "video/mp4"}
LISTEN = "fal-ai/elevenlabs/speech-to-text/scribe-v2"
QUEUE = "https://queue.fal.run/"
PAGE = Path(__file__).with_suffix(".html")
DATA = "/*DATA*/ null"


@dataclass(frozen=True)
class Made:
    path: Path
    url: str  # what the next endpoint receives
    seconds: float = 0  # how long it took
    usd: Decimal = Decimal(0)


@dataclass(frozen=True)
class Seen:
    """What can be measured of a clip without watching it."""

    first_image: float | None  # how much the first image is the starting one (1: the same)
    heard: str = ""
    wrong: float | None = None  # the part of the words that is not what was written


class Provider(Protocol):
    async def call(self, endpoint: str, payload: Mapping[str, Any]) -> dict[str, Any]: ...

    async def fetch(self, url: str, dest: Path) -> Path: ...


class FalQueue(FalBackend):
    """Any endpoint of fal through its queue, at the addresses the queue answers with."""

    wait_s = 3.0
    limit_s = 1500.0
    jobs: Path  # where a job being made is written down, to be found again after a restart

    async def call(self, endpoint: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        sent = json.dumps([endpoint, payload], sort_keys=True, ensure_ascii=False).encode()
        kept = self.jobs / f"{hashlib.sha256(sent).hexdigest()[:24]}.json"
        if await asyncio.to_thread(kept.is_file):  # sent before, and never answered here
            job = json.loads(await asyncio.to_thread(kept.read_text, "utf-8"))
        else:
            job = (
                await self.send(
                    "POST", f"{self.queue_url}/{endpoint}", self._headers, json=dict(payload)
                )
            ).json()
            await asyncio.to_thread(self.jobs.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(kept.write_text, json.dumps(job), "utf-8")
        status_url, answer_url = str(job.get("status_url")), str(job.get("response_url"))
        if not (status_url.startswith(QUEUE) and answer_url.startswith(QUEUE)):
            raise ProviderError(f"{endpoint}: the queue gave no address to follow")
        until = time.monotonic() + self.limit_s
        while time.monotonic() < until:
            status = await self._read(status_url)
            if status.get("status") == "COMPLETED":
                try:
                    if status.get("error"):
                        raise ProviderError(f"{endpoint}: {status['error']}")
                    return await self._read(answer_url)
                except ProviderError as exc:
                    # Refused or broken there, it will never answer: ask anew next time. A cut
                    # connection says nothing of the job, which is kept.
                    if not isinstance(exc.__cause__, httpx.HTTPError):
                        await asyncio.to_thread(kept.unlink, missing_ok=True)
                    raise
            await asyncio.sleep(self.wait_s)
        raise ProviderError(f"{endpoint}: nothing after {self.limit_s:.0f} s ({status_url})")

    async def _read(self, url: str) -> dict[str, Any]:
        """An answer of the queue. Reading is free: a cut connection is tried again."""
        for left in (3, 2, 1, 0):
            try:
                return dict((await self.send("GET", url, self._headers)).json())
            except ProviderError as exc:
                if not left or not exc.is_retryable:
                    raise
                await asyncio.sleep(self.wait_s)
        raise AssertionError("unreachable")

    async def fetch(self, url: str, dest: Path) -> Path:
        return await self.stream_to(url, dest, {})


def fal_queue(smoke: Smoke, jobs: Path) -> FalQueue:
    if smoke.settings.fal_key is None:
        raise ConfigError("FAL_KEY is not set (environment or .env)")
    caps = smoke.registry.get("fal.muse-video-2").model_copy(update={"backend_id": "fal"})
    queue = FalQueue(caps, api_key=smoke.settings.fal_key)
    queue.jobs = jobs
    return queue


class FakeQueue:
    """The endpoints without fal: a clip, a sound or the words that were asked, made by FFmpeg."""

    def __init__(self, media: MediaTools, folder: Path, plan: DialogueSet, shot: str) -> None:
        self.media, self.folder = media, folder
        self.words, self.shot = plan.words_of(shot), plan.shots[shot]
        self.calls: list[str] = []

    async def call(self, endpoint: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        n = len(self.calls)
        self.calls.append(endpoint)
        await asyncio.to_thread(self.folder.mkdir, parents=True, exist_ok=True)
        s = self.shot.seconds
        tone = ("-f", "lavfi", "-t", str(s), "-i", f"sine=frequency={220 + 40 * n}")
        if endpoint == LISTEN:
            return {"words": self._said()}
        if "tts" in endpoint or "audio" in endpoint or "voice" in endpoint or "speech" in endpoint:
            path = self.folder / f"{n}.mp3"
            await self.media.ffmpeg(*tone, "-t", "3" if "tts" in endpoint else str(s), str(path))
            found = {"url": f"https://fake.test/{path.name}"}
            return {"audio": found, "stems": [{"type": "sfx", "audio": found}]}
        w, h = output_size(str(self.words["ratio"]))
        look = f"testsrc=size={w}x{h}:rate=24,hue=h={(n * 47) % 360}"
        if "image" in endpoint.split("/")[1] or "banana" in endpoint:
            path = self.folder / f"{n}.png"
            await self.media.ffmpeg("-f", "lavfi", "-i", look, "-frames:v", "1", str(path))
            return {"images": [{"url": f"https://fake.test/{path.name}"}]}
        path = self.folder / f"{n}.mp4"
        await self.media.ffmpeg(
            *("-f", "lavfi", "-t", str(s), "-i", look, *tone),
            *("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac"),
            str(path),
        )
        return {"video": {"url": f"https://fake.test/{path.name}"}}

    def _said(self) -> list[dict[str, Any]]:
        text = " ".join(str(self.words[k]) for k in LINES if k in self.words).split()
        step = (self.shot.seconds - 1) / max(len(text), 1)
        return [
            {"type": "word", "text": t, "start": 0.5 + i * step, "end": 0.4 + (i + 1) * step}
            for i, t in enumerate(text)
        ]

    async def fetch(self, url: str, dest: Path) -> Path:
        return Path(await asyncio.to_thread(shutil.copyfile, self.folder / Path(url).name, dest))


LINES = ("line", "other_line")


def words_heard(answer: Mapping[str, Any]) -> list[Word]:
    return [
        Word(str(w["text"]), float(w["start"]), float(w["end"]), str(w.get("speaker_id") or ""))
        for w in answer.get("words", [])
        if w.get("type", "word") == "word" and w.get("start") is not None
    ]


@dataclass
class Bench:
    """One shot, made in the ways asked for. A step is made once, whoever needs it."""

    smoke: Smoke
    plan: DialogueSet
    shot: str
    source: Path
    provider: Provider
    media: MediaTools
    folder: Path
    fake: bool = False
    max_usd: Decimal = Decimal(5)  # for this trial, whatever was paid in earlier runs included
    _made: dict[str, asyncio.Task[Made | None]] = field(default_factory=dict)
    _under_way: Decimal = Decimal(0)
    _told: list[StudioError] = field(default_factory=list)

    @property
    def words(self) -> dict[str, Any]:
        return self.plan.words_of(self.shot)

    @property
    def seconds(self) -> int:
        return self.plan.shots[self.shot].seconds

    # ------------------------------------------------------------ what needs what
    async def made(self, name: str) -> Made | None:
        """A step, made or being made: whoever comes second waits for the same one."""
        if name not in self._made:
            self._made[name] = asyncio.create_task(self._make(name))
        return await asyncio.shield(self._made[name])

    async def _needed(self, value: Any) -> dict[str, Made | None]:
        """Every step `value` needs, through the words of the shot."""
        names = re.findall(r"\{([a-z_]+)\}", json.dumps(value))

        async def one(name: str) -> dict[str, Made | None]:
            if name == SOURCE:
                return {name: Made(self.source, data_url(self.source))}
            if name in self.plan.steps:
                return {name: await self.made(name)}
            return await self._needed(self.words.get(name, ""))

        seen: dict[str, Made | None] = {}
        for found in await asyncio.gather(*(one(n) for n in dict.fromkeys(names))):
            seen |= found
        return seen

    async def _make(self, name: str) -> Made | None:
        try:
            return await self._step(name)
        except StudioError as exc:
            if exc not in self._told:  # said once, by the step that failed
                self._told.append(exc)
                print(f"  {name}: {exc}")
            raise

    async def _step(self, name: str) -> Made | None:
        step = self.plan.steps[name]
        if step.local is not None:
            needed = await self._needed(step.of)
            paths = {k: m.path if m else None for k, m in needed.items()}
            of = {k: v for k, v in fill(step.of, {**self.words, **paths}).items()}
            missing = {k for k in step.of if not isinstance(of.get(k), Path)}
            return await self._here(name, step.local, {k: of[k] for k in of if k not in missing})
        needed = await self._needed(step.input)
        urls = {k: m.url if m else None for k, m in needed.items()}
        payload = fill(step.input, {**self.words, **urls})
        assert step.endpoint is not None
        answer, usd, took = await self.ask(
            name, step.endpoint, payload, self.plan.price(self.shot, name)
        )
        if step.makes == "words":
            return Made(self._file(name, payload, ".answer.json"), "", took, usd)
        url = pick(answer, step.output)
        if url is None:
            if step.optional:
                return None
            raise ProviderError(f"{step.endpoint}: nothing at {step.output} in its answer")
        found = re.search(r"\.(png|jpe?g|webp|mp3|wav|mp4)(?:$|\?)", url)
        path = self._file(name, payload, f".{found[1]}" if found else SUFFIX[step.makes])
        if not path.is_file():
            await self.provider.fetch(url, path)
            await self._store(name, step.endpoint, path)
        return Made(path, url, took, usd)

    def _file(self, name: str, payload: Any, suffix: str) -> Path:
        sent = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
        return self.folder / "steps" / f"{name}-{hashlib.sha256(sent).hexdigest()[:12]}{suffix}"

    async def _store(self, name: str, endpoint: str, path: Path) -> None:
        if self.fake:
            return
        meta = {"dialogue_set": {"shot": self.shot, "step": name, "endpoint": endpoint}}
        async with self.smoke.assets() as assets:
            data = await asyncio.to_thread(path.read_bytes)
            await assets.put(data, mime=TYPES[path.suffix], meta=meta)

    # ------------------------------------------------------------ paid calls
    async def ask(
        self, name: str, endpoint: str, payload: Mapping[str, Any], usd: Decimal
    ) -> tuple[dict[str, Any], Decimal, float]:
        """What the endpoint answers, paid once: the answer is kept beside its request."""
        kept = self._file(name, payload, ".answer.json")
        if await asyncio.to_thread(kept.is_file):
            saved = json.loads(await asyncio.to_thread(kept.read_text, "utf-8"))
            return saved["answer"], Decimal(saved["usd"]), saved["seconds"]
        if problems := input_problems(endpoint, payload):
            raise InvalidInput(f"{endpoint}: {problems[0]}")
        so_far = self.spent() + self._under_way
        if so_far + usd > self.max_usd:
            raise BudgetExceeded(f"{name}: {so_far:.2f} $ so far, {self.max_usd} $ at most")
        self._under_way += usd
        try:
            return await self._pay(name, endpoint, payload, usd, kept)
        finally:
            self._under_way -= usd

    def spent(self) -> Decimal:
        """What the answers kept in the folder cost."""
        kept = (self.folder / "steps").glob("*.answer.json")
        return sum((Decimal(json.loads(p.read_text("utf-8"))["usd"]) for p in kept), Decimal(0))

    async def _pay(
        self, name: str, endpoint: str, payload: Mapping[str, Any], usd: Decimal, kept: Path
    ) -> tuple[dict[str, Any], Decimal, float]:
        await asyncio.to_thread(kept.parent.mkdir, parents=True, exist_ok=True)
        request = {"endpoint": endpoint, "input": dict(payload), "estimated_usd": str(usd)}
        await asyncio.to_thread(
            self._file(name, payload, ".request.json").write_text,
            json.dumps(request, indent=1, ensure_ascii=False),
            "utf-8",
        )
        started = time.monotonic()
        async with self.smoke.guard.spend(
            provider=f"fal:{endpoint}", usd=usd, units=1, unit="calls", scope="system"
        ) as spend:
            answer = await self.provider.call(endpoint, payload)
            cost = (answer.get("usage") or {}).get("cost")
            if isinstance(cost, int | float) and cost > 0:
                usd = Decimal(str(cost)).quantize(Decimal("0.0001"))
                spend.record(usd)
        took = round(time.monotonic() - started, 1)
        print(f"  {name}: {took:.0f} s, {usd} $")
        saved = {"answer": answer, "usd": str(usd), "seconds": took}
        await asyncio.to_thread(kept.write_text, json.dumps(saved, ensure_ascii=False), "utf-8")
        return answer, usd, took

    # ------------------------------------------------------------ made here, for nothing
    async def _here(self, name: str, kind: str, of: Mapping[str, Path]) -> Made:
        suffix = ".mp3" if kind in ("fit", "sound", "cast") else ".mp4"
        path = self._file(name, [kind, self.seconds, *map(str, of.values())], suffix)
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        with_, make = self.plan.steps[name].with_, self.media.ffmpeg
        mp3 = ("-ar", "44100", "-b:a", "192k", str(path))
        h264 = ("-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path))
        match kind:
            case "sound":
                await make("-i", str(of["film"]), "-vn", *mp3)
            case "fit":
                lasts = await self._lasts(of["sound"])
                room = self.seconds - with_["before_s"] - 0.2
                pace = max(lasts / room, 1.0)
                if pace > with_["faster_at_most"]:
                    raise InvalidInput(f"the line lasts {lasts:.1f} s: too long for this shot")
                # The silence goes first: after `atempo`, FFmpeg forgets it when it counts to -t.
                delay = round(with_["before_s"] * 1000 * pace)
                fit = f"adelay={delay}:all=1,atempo={pace:.4f},apad"
                await make("-i", str(of["sound"]), "-af", fit, "-t", str(self.seconds), *mp3)
            case "still":
                w, h = output_size(str(self.words["ratio"]))
                size = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
                lasts = with_["seconds"]
                await make(
                    *("-loop", "1", "-framerate", "24", "-t", str(lasts), "-i", str(of["picture"])),
                    *("-f", "lavfi", "-t", str(lasts), "-i", "anullsrc=r=44100:cl=stereo"),
                    *("-vf", size, *h264),
                )
            case "cast":
                await make(*await self._cast(of), "-map", "[out]", *mp3)
            case "mix":
                sounds = [of["voice"], *([of["around"]] if "around" in of else [])]
                inputs = [arg for p in sounds for arg in ("-i", str(p))]
                tracks = "".join(f"[{n + 1}:a]" for n in range(len(sounds)))
                together = f"{tracks}amix=inputs={len(sounds)}:normalize=0,apad[a]"
                await make(
                    *("-i", str(of["film"]), *inputs, "-filter_complex", together),
                    *("-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-shortest"),
                    *("-t", f"{await self._lasts(of['film']):.3f}", str(path)),
                )
        return Made(path, data_url(path))

    async def _cast(self, of: Mapping[str, Path]) -> list[str]:
        """Each voice, only while its own line is heard."""
        saved = json.loads(await asyncio.to_thread(of["heard"].read_text, "utf-8"))
        who = [k for k in LINES if k in of]
        lines = [Line(k, self.shot, k, str(self.words[k])) for k in who]
        said = compare(lines, words_heard(saved["answer"]))
        parts, last = [], len(said) - 1
        for n, one in enumerate(said):
            if one.start_s is None or one.end_s is None:
                raise InvalidInput(f"nobody says « {one.line.text} » in this clip")
            before = said[n - 1].end_s if n else None
            after = said[n + 1].start_s if n < last else None
            a = 0.0 if before is None else (before + one.start_s) / 2
            b = float(self.seconds) if after is None else (one.end_s + after) / 2
            parts.append(f"[{n}:a]volume=0:enable='not(between(t,{a:.3f},{b:.3f}))'[v{n}]")
        mix = "".join(f"[v{n}]" for n in range(len(said))) + f"amix=inputs={len(said)}:normalize=0"
        inputs = [arg for k in who for arg in ("-i", str(of[k]))]
        return [*inputs, "-filter_complex", ";".join([*parts, f"{mix}[out]"])]

    async def _lasts(self, path: Path) -> float:
        return (await self.media.probe(path)).duration_ms / 1000  # type: ignore[operator]

    # ------------------------------------------------------------ what comes out of it
    async def look(self, clip: Path) -> Seen:
        """The first image against the starting one, and the words against the script."""
        opens = next(iter((await self._needed("{opens}")).values()))
        w, h = output_size(str(self.words["ratio"]))
        size = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
        said = await self.media.ffmpeg_says(
            *("-i", str(clip), "-i", str(opens.path if opens else self.source)),
            "-filter_complex",
            f"[0:v]trim=end_frame=1,{size},format=yuv420p[a];[1:v]{size},format=yuv420p[b];[a][b]ssim",
            *("-frames:v", "1", "-f", "null", "-"),
        )
        found = re.search(r"All:([\d.]+)", said)
        first = float(found[1]) if found else None
        lines = [Line(k, self.shot, k, str(self.words[k])) for k in LINES if k in self.words]
        if not lines:
            return Seen(first)
        sound = clip.with_suffix(".mp3")
        await self.media.ffmpeg("-i", str(clip), "-vn", "-ac", "1", "-b:a", "96k", str(sound))
        payload = {"audio_url": data_url(sound), "diarize": True, "tag_audio_events": False}
        answer, _, _ = await self.ask("listened", LISTEN, payload, self.listening)
        heard = compare(lines, words_heard(answer))
        weight = sum(len(line.text) for line in lines)
        wrong = sum(s.distance * len(s.line.text) for s in heard) / weight
        return Seen(first, " / ".join(s.heard for s in heard), round(wrong, 3))

    @property
    def listening(self) -> Decimal:
        price = self.plan.prices[LISTEN].usd * self.seconds / 60
        return price.quantize(Decimal("0.0001"))

    async def run(self, ways: Sequence[str]) -> Path:
        """Every way, side by side; one that fails says why and does not stop the others."""
        found = await asyncio.gather(*(self._way(w) for w in ways), return_exceptions=True)
        for one in found:
            if isinstance(one, BaseException) and not isinstance(one, StudioError):
                raise one
        return await self._page(dict(zip(ways, found, strict=True)))

    async def _way(self, way: str) -> Made:
        made = await self.made(self.plan.ways[way].last)
        assert made is not None  # the last step of a way is never optional
        return made

    async def _page(self, found: Mapping[str, Made | BaseException]) -> Path:
        report = self.folder / "report"
        await asyncio.to_thread(report.mkdir, parents=True, exist_ok=True)
        order = await asyncio.to_thread(self._order, list(found))
        clips = []
        for letter, way in order.items():
            about, one = self.plan.ways[way], found[way]
            entry: dict[str, Any] = {"letter": letter, "label": about.label, "says": about.says}
            if isinstance(one, Made):
                clip = report / f"{letter.lower()}.mp4"
                await self._level(one.path, clip)
                seen = await self.look(clip)
                steps = self.plan.needed(self.shot, way)
                spent = [m for s in steps if (m := await self.made(s)) is not None]
                entry |= {
                    "file": clip.name,
                    "usd": str(sum((m.usd for m in spent), Decimal(0))),
                    "minutes": round(sum(m.seconds for m in spent) / 60, 1),
                    "first_image": seen.first_image,
                    "heard": seen.heard,
                    "wrong": seen.wrong,
                }
            else:
                entry["failed"] = str(one)
            clips.append(entry)
        about_shot = self.plan.shots[self.shot]
        opens = next(iter((await self._needed("{opens}")).values()))
        picture = report / f"start{(opens.path if opens else self.source).suffix}"
        shutil.copyfile(opens.path if opens else self.source, picture)
        voices = {}
        for key, label in (("sample", "voice"), ("other_sample", "other_voice")):
            if key in self._made and (made := await self.made(key)) is not None:
                voices[str(self.words[label])] = f"{key}{made.path.suffix}"
                shutil.copyfile(made.path, report / voices[str(self.words[label])])
        speaks = any(k in self.words for k in LINES)
        data = {
            "shot": about_shot.label,
            "why": about_shot.why,
            "picture": picture.name,
            "portrait": output_size(str(self.words["ratio"]))[0]
            < output_size(str(self.words["ratio"]))[1],
            "lines": [str(self.words[k]) for k in LINES if k in self.words],
            "voices": voices,
            "questions": {
                k: v for k, v in self.plan.questions.items() if speaks or k not in ("lips", "voice")
            },
            "clips": clips,
            "fake": self.fake,
        }
        page = report / "index.html"
        text = PAGE.read_text("utf-8")
        if text.count(DATA) != 1:
            raise ConfigError(f"{PAGE.name}: no place for the results ({DATA})")
        text = text.replace(DATA, _script_json(data))
        await asyncio.to_thread(page.write_text, text, "utf-8")
        (self.folder / "results.json").write_text(
            json.dumps(data, indent=1, ensure_ascii=False), "utf-8"
        )
        return page

    def _order(self, ways: Sequence[str]) -> dict[str, str]:
        """Which letter hides which way: drawn once, kept, completed when a way is added."""
        kept = self.folder / "letters.json"
        order: dict[str, str] = json.loads(kept.read_text("utf-8")) if kept.is_file() else {}
        left = [w for w in ways if w not in order.values()]
        secrets.SystemRandom().shuffle(left)
        for way in left:
            order[chr(ord("A") + len(order))] = way
        kept.write_text(json.dumps(order), "utf-8")
        return {letter: way for letter, way in order.items() if way in ways}

    async def _level(self, src: Path, dst: Path) -> None:
        """The clip as it is shown: the same loudness for all, so nobody wins by being louder."""
        sound = ("-af", "loudnorm=I=-18:TP=-2:LRA=11", "-c:a", "aac", "-ar", "48000")
        has = (await self.media.probe(src)).has_audio
        await self.media.ffmpeg(
            *("-i", str(src), "-c:v", "copy", *(sound if has else ())),
            *("-map_metadata", "-1", "-movflags", "+faststart", str(dst)),
        )


def data_url(path: Path) -> str:
    return f"data:{TYPES[path.suffix]};base64,{base64.b64encode(path.read_bytes()).decode()}"


def _script_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")


def show_prices(plan: DialogueSet, shots: Sequence[str], ways: Sequence[str] | None) -> Decimal:
    total = Decimal(0)
    for name in shots:
        shot = plan.shots[name]
        mine = [w for w in shot.ways if ways is None or w in ways]
        steps = plan.plan(name, mine)
        heard = len(mine) * Decimal("0.0011") if any(k in shot.words for k in LINES) else 0
        usd = plan.total(name, steps) + heard
        total += usd
        print(f"\n{shot.label} ({shot.seconds} s, --shot {name}): {usd:.2f} $")
        for way in mine:
            alone = plan.total(name, plan.needed(name, way))
            print(f"  {alone:5.2f} $ seule   {plan.ways[way].label} ({way})")
    print(f"\nEn tout, ce qui est commun payé une fois : {total:.2f} $")
    return total


def requests_of(plan: DialogueSet, shot: str, ways: Sequence[str]) -> list[tuple[str, str, Any]]:
    """What would be sent, step by step, with a stand-in for what is not made yet."""
    steps, words = plan.plan(shot, ways), plan.words_of(shot)
    stand_in = {SOURCE: "https://example.test/source.png"}
    stand_in |= {n: f"https://example.test/{n}{SUFFIX[plan.steps[n].makes]}" for n in steps}
    return [
        (n, str(s.endpoint), fill(s.input, {**words, **stand_in}))
        for n in steps
        if (s := plan.steps[n]).endpoint is not None
    ]


async def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--shot", help="which trial (every one with --dry-run)")
    parser.add_argument("--ways", help="only these ways, separated by commas")
    parser.add_argument("--step", help="only this step and what it needs, to look at it first")
    parser.add_argument("--image", type=Path, help="the picture everything starts from")
    parser.add_argument("--out", type=Path, default=Path(".data/dialogue"))
    parser.add_argument("--max-usd", type=Decimal, default=Decimal(5))
    parser.add_argument("--yes", action="store_true", help="do not ask before spending")
    parser.add_argument("--dry-run", action="store_true", help="prices and requests, nothing sent")
    parser.add_argument("--fake", action="store_true", help="stand-ins made here, nothing sent")
    args = parser.parse_args()

    plan = load_dialogue_set(Path("config"))
    ways = args.ways.split(",") if args.ways else None
    if args.shot and args.shot not in plan.shots:
        raise SystemExit(f"--shot: one of {', '.join(plan.shots)}")
    if args.step and args.step not in plan.steps:
        raise SystemExit(f"--step: one of {', '.join(plan.steps)}")
    if args.dry_run:
        shots = [args.shot] if args.shot else list(plan.shots)
        for name in shots:
            mine = [w for w in plan.shots[name].ways if ways is None or w in ways]
            for step, endpoint, payload in requests_of(plan, name, mine):
                if problems := input_problems(endpoint, payload):
                    raise SystemExit(f"{name}, {step}: {endpoint}: {problems[0]}")
        show_prices(plan, shots, ways)
        print("Rien n’a été envoyé.")
        return 0
    if not args.shot or not args.image:
        raise SystemExit("--shot and --image are needed")
    mine = [w for w in plan.shots[args.shot].ways if ways is None or w in ways]
    usd = show_prices(plan, [args.shot], ways)
    if usd > args.max_usd:
        raise SystemExit(f"{usd:.2f} $ is above --max-usd {args.max_usd} $")
    folder = args.out / (f"{args.shot}-fake" if args.fake else args.shot)
    async with Smoke.open("dialogue", args.out / "log") as smoke:
        media = MediaTools(smoke.assets_config.media)
        provider: Provider
        if args.fake:
            provider = FakeQueue(media, folder / "fake", plan, args.shot)
        else:
            provider = fal_queue(smoke, folder / "jobs")
            left = await smoke.guard.estimate_usd(
                usd, scope="system", confirm_above_usd=args.max_usd
            )
            if left.blocking is not None:
                raise SystemExit(f"the {left.blocking.scope} cap would be exceeded")
            if not args.yes:
                answer = await asyncio.to_thread(input, "Spend it? [y/N] ")
                if answer.strip().lower() not in ("y", "yes"):
                    raise SystemExit("cancelled, nothing spent")
        # As a PNG: every endpoint reads one, not every one says it reads WebP.
        source = folder / "source.png"
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
        await media.ffmpeg("-i", str(args.image), "-frames:v", "1", str(source))
        bench = Bench(
            *(smoke, plan, args.shot, source, provider, media, folder),
            fake=args.fake,
            max_usd=args.max_usd,
        )
        if args.step:
            made = await bench.made(args.step)
            print(f"spent: {bench.spent():.2f} $\n{args.step}: {made.path if made else 'nothing'}")
            return 0
        page = await bench.run(mine)
        if isinstance(provider, FalQueue):
            await provider.aclose()
    failed = [
        c
        for c in json.loads((folder / "results.json").read_text("utf-8"))["clips"]
        if "failed" in c
    ]
    for clip in failed:
        print(f"  {clip['label']}: {clip['failed']}")
    print(f"spent: {bench.spent():.2f} $")
    print(f"page: {page}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
