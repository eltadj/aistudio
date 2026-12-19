"""Real Muse Video 2 call (ticket M3-08): one short clip, about 0.64 $ for 4 s. By hand only.

    uv run python scripts/smoke_muse_video.py                      # Meta API, text only
    uv run python scripts/smoke_muse_video.py --backend fal.muse-video-2 --image mira.png

Needs META_MODEL_API_KEY (or FAL_KEY for fal) and the local stack. Shows the exact request
and its estimate, asks before spending, then checks the stored MP4: frame of the ratio,
duration, 24 fps, soundtrack. Outputs and request.json land in .data/smoke/.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

from _smoke import Checks, Smoke, arguments

from studio_core.ir.lab import GenerationSpec
from studio_core.providers.base import (
    OUTPUT_SIZES,
    JobState,
    ResolvedReferences,
)

PROMPT = (
    "A small round robot waters a potted fern on a sunny windowsill, then turns to the camera "
    "and waves. Soft morning light, gentle camera push-in. The robot hums a short happy tune."
)


async def main() -> int:
    parser = arguments(__doc__.splitlines()[0], "meta.muse-video-2", max_usd=1.0)
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--duration", type=int, default=4)
    parser.add_argument("--ratio", default="9:16")
    parser.add_argument("--image", type=Path, help="identity reference (@Image1)")
    args = parser.parse_args()

    async with Smoke.open("muse-video", args.out, dry_run=args.dry_run) as smoke:
        backend, caps = smoke.backend(args.backend, "video")
        prompt, references, resolved = args.prompt, [], []
        if args.image is not None:
            ref, res = await smoke.reference(args.image, "the robot")
            references, resolved = [ref], [res]
            if "@Image1" not in prompt:
                prompt += " Keep the robot exactly as in @Image1."
        spec = GenerationSpec(
            media="video",
            operator="generate",
            backend_id=args.backend,
            prompt=prompt,
            references=references,
            params={"duration": args.duration, "ratio": args.ratio},
        )
        request = backend.build(spec, ResolvedReferences(items=resolved))
        await smoke.estimate_and_confirm(request, args.max_usd, args.yes)

        started = time.monotonic()
        submitted = await smoke.guard.submit(
            backend, request, units=args.duration, unit="seconds", scope="system"
        )
        print(f"submitted {submitted.handle.provider_job_id}")
        status = await backend.poll(submitted.handle)
        while not status.done:
            if time.monotonic() - started > caps.timeout_s:
                print(f"timed out after {caps.timeout_s:.0f} s; reservation kept for review")
                return 1
            await asyncio.sleep(caps.poll_interval_s)
            status = await backend.poll(submitted.handle)
            print(f"  {status.state} after {time.monotonic() - started:.0f} s")
        if status.state is JobState.FAILED:
            await smoke.guard.settle(submitted.reservation.id, 0)  # a failed render is not billed
            print(f"failed: {status.error_code} {status.error_message}")
            return 1

        path = await backend.download(submitted.handle, smoke.folder / "clip.mp4")
        (stored,) = await smoke.store_outputs(request, [path])
        await smoke.guard.settle(submitted.reservation.id, request.estimated_cost_usd)
        await backend.aclose()

        asset, checks = stored.asset, Checks()
        width, height = OUTPUT_SIZES[caps.resolution or "720p"][args.ratio]
        checks.check((asset.width, asset.height) == (width, height), f"frame {width}x{height}")
        duration = (asset.duration_ms or 0) / 1000
        checks.check(abs(duration - args.duration) <= 0.5, f"duration {duration:.2f} s")
        checks.check(asset.fps is not None and float(asset.fps) == 24, f"fps {asset.fps}")
        audio = asset.meta.get("media", {}).get("audio")
        checks.check(audio is not None, f"soundtrack {audio}")
        print(f"rendered in {time.monotonic() - started:.0f} s; files in {smoke.folder}")
        return checks.exit_code


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
