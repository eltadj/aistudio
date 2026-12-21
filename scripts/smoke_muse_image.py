"""Real image call (M3-08, ST-13): Muse Image 2 or Nano Banana 3, generated or edited. By hand.

    uv run python scripts/smoke_muse_image.py                       # Meta API, generate
    uv run python scripts/smoke_muse_image.py --edit portrait.png   # then edit that picture
    uv run python scripts/smoke_muse_image.py --backend fal.muse-image-2 --n 2
    uv run python scripts/smoke_muse_image.py --backend fal.nano-banana-3 --ratio 3:4  # ST-13

Needs META_MODEL_API_KEY (or FAL_KEY for fal) and the local stack. Shows the exact request
and its estimate, asks before spending, then checks every stored picture: count and size.
This is also where the assumed field names (images, mask, image_urls, image_size…) meet the
real API: a 400 here names the field to fix in the adapter and its cassettes.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from _smoke import Checks, Smoke, arguments

from studio_core.ir.lab import GenerationSpec
from studio_core.providers.base import ResolvedReferences
from studio_core.providers.params import check_params

PROMPT = (
    "Character concept sheet of a small round robot with a teal body, one big friendly eye "
    "and a tiny watering can, plain light grey background, soft studio light."
)
INSTRUCTION = "Give the robot a small yellow scarf; keep everything else the same."


async def main() -> int:
    parser = arguments(__doc__.splitlines()[0], "meta.muse-image-2", max_usd=0.5)
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--size", default="832x1216", help="models sized in pixels")
    parser.add_argument("--ratio", default=None, help="models framed by ratio (Nano Banana 3)")
    parser.add_argument("--n", type=int, default=1, help="number of images")
    parser.add_argument("--edit", type=Path, help="edit this picture instead of generating")
    parser.add_argument("--instruction", default=INSTRUCTION)
    args = parser.parse_args()

    async with Smoke.open("muse-image", args.out, dry_run=args.dry_run) as smoke:
        backend, caps = smoke.backend(args.backend, "image")
        expected: tuple[int, int] | None
        if args.edit is None:
            if caps.image_sizes is None:  # framed by ratio: the model picks the pixels
                picked = {"ratio": args.ratio} if args.ratio else {}
                params = check_params(caps.params, picked, "generate").params
                expected = None
            else:
                params = {"size": args.size}
                expected = (int(args.size.split("x")[0]), int(args.size.split("x")[1]))
            spec = GenerationSpec(
                media="image", operator="generate", backend_id=args.backend,
                prompt=args.prompt, params=params, n_outputs=args.n,
            )  # fmt: skip
            refs = ResolvedReferences(items=[])
        else:
            source = await smoke.source(args.edit)
            spec = GenerationSpec(
                media="image", operator="edit", backend_id=args.backend,
                instruction=args.instruction, source_asset_id=source.asset_id, n_outputs=args.n,
            )  # fmt: skip
            refs = ResolvedReferences(items=[], source=source)
            expected = (source.width, source.height)
        request = backend.build(spec, refs)
        await smoke.estimate_and_confirm(request, args.max_usd, args.yes)

        async with smoke.guard.spend(
            provider=args.backend,
            usd=request.estimated_cost_usd,
            units=args.n,
            unit="images",
            scope="system",
        ):
            paths = await backend.run(request, smoke.folder)  # settled on exit
        stored = await smoke.store_outputs(request, paths)
        await backend.aclose()

        checks = Checks()
        checks.check(len(stored) == args.n, f"{len(stored)} image(s) of {args.n}")
        for s in stored:
            a = s.asset
            size = f"{a.sha256[:12]}: {a.width}x{a.height}"
            checks.check(expected is None or (a.width, a.height) == expected, size)
        print(f"files in {smoke.folder}")
        return checks.exit_code


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
