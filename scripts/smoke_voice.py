"""Real ElevenLabs calls (ticket M3-08): a voice design and, with --voice-id, one spoken line.
About 0.06 $ in all. By hand only.

    uv run python scripts/smoke_voice.py                            # voice design, 3 previews
    uv run python scripts/smoke_voice.py --voice-id <an id from your ElevenLabs voices>

Needs ELEVENLABS_API_KEY and the local stack. Shows each exact request and its estimate, asks
before spending, then checks the stored WAVs: 24 kHz PCM, length, and the voice they name
(generated_voice_id for a preview, voice_id for speech). A 400 here names the field to fix in
the adapter and its cassettes.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from _smoke import Checks, Smoke, arguments

from studio_core.assets import StoredAsset
from studio_core.ir.lab import GenerationSpec
from studio_core.providers.base import ResolvedReferences

DESCRIPTION = "A small, cheerful robot voice, bright and quick, with a slight metallic buzz."
PREVIEW = (
    "Good morning! The fern looks thirsty again, so I brought the little watering can. "
    "Two drops, not three. Last time it sulked for a week, and so did I."
)
LINE = "Two drops, not three. Last time it sulked for a week."


async def main() -> int:
    parser = arguments(__doc__.splitlines()[0], "elevenlabs.voice-design", max_usd=0.5)
    parser.add_argument("--description", default=DESCRIPTION)
    parser.add_argument("--text", default=PREVIEW, help="preview line (100-1000 characters)")
    parser.add_argument("--previews", type=int, default=3)
    parser.add_argument("--voice-id", help="also speak --line with this voice (elevenlabs.tts)")
    parser.add_argument("--line", default=LINE)
    args = parser.parse_args()

    checks = Checks()
    async with Smoke.open("voice", args.out, dry_run=args.dry_run) as smoke:
        design, _caps = smoke.backend(args.backend, "voice")
        spec = GenerationSpec(
            media="audio", operator="voice_design", backend_id=args.backend,
            prompt=args.description, params={"text": args.text}, n_outputs=args.previews,
        )  # fmt: skip
        stored = await speak(smoke, design, spec, args)
        checks.check(len(stored) == args.previews, f"{len(stored)} preview(s) of {args.previews}")
        ids = [s.asset.meta.get("voice", {}).get("generated_voice_id") for s in stored]
        checks.check(all(ids) and len(set(ids)) == len(ids), f"generated voice ids {ids}")
        check_wavs(checks, stored)

        if args.voice_id:
            tts, _ = smoke.backend("elevenlabs.tts", "voice")
            line = GenerationSpec(
                media="audio", operator="tts", backend_id="elevenlabs.tts",
                prompt=args.line, params={"voice_id": args.voice_id},
            )  # fmt: skip
            (speech,) = await speak(smoke, tts, line, args)
            voice = speech.asset.meta.get("voice", {})
            checks.check(voice.get("voice_id") == args.voice_id, f"voice {voice}")
            check_wavs(checks, [speech])
        print(f"files in {smoke.folder}")
    return checks.exit_code


async def speak(
    smoke: Smoke, backend: Any, spec: GenerationSpec, args: argparse.Namespace
) -> list[StoredAsset]:
    """Build, confirm, spend through BudgetGuard, then store the WAVs at once."""
    request = backend.build(spec, ResolvedReferences(items=[]))
    await smoke.estimate_and_confirm(request, args.max_usd, args.yes)
    async with smoke.guard.spend(
        provider=spec.backend_id,
        usd=request.estimated_cost_usd,
        units=len(spec.params.get("text") or spec.prompt),
        unit="characters",
        scope="system",
    ):
        paths = await backend.run(request, smoke.folder / spec.operator)
    stored = await smoke.store_outputs(request, paths)
    await backend.aclose()
    return stored


def check_wavs(checks: Checks, stored: list[StoredAsset]) -> None:
    for s in stored:
        a = s.asset
        audio = a.meta.get("media", {}).get("audio", {})
        rate = audio.get("sample_rate")
        pcm = a.mime == "audio/wav" and rate in (24000, "24000")
        checks.check(pcm, f"{a.sha256[:12]} {rate} Hz")
        checks.check((a.duration_ms or 0) >= 500, f"{a.sha256[:12]} lasts {a.duration_ms} ms")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
