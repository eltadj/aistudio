"""The golden episode: from an idea to the files to publish, on fake back ends (M8-06).

    uv run python scripts/run_golden_episode.py [--out DIR]

It needs Docker (Postgres and MinIO start by themselves, or `TEST_DATABASE_URL` and
`TEST_S3_ENDPOINT_URL` name running ones), FFmpeg, and Temporal (`TEST_TEMPORAL_ADDRESS`, else
a test server is downloaded). It calls no provider: an address outside this machine fails the
run. `--out` keeps the videos, the subtitles and the timeline. The journey itself is
`tests/golden/test_golden_episode.py`.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, help="keep the files of the episode there")
    args = parser.parse_args(argv)
    env = dict(os.environ)
    if args.out:
        env["GOLDEN_OUT"] = str(args.out.resolve())
    run = [sys.executable, "-m", "pytest", "-q", "-m", "golden", "tests/golden"]
    # A skipped golden episode is not a passed one: -rs says why, and pytest's own code is 0.
    done = subprocess.run([*run, "-rs"], cwd=ROOT, env=env, capture_output=True, text=True)
    print(done.stdout, done.stderr, sep="", end="")
    if done.returncode != 0:
        return done.returncode
    if " passed" not in done.stdout or " skipped" in done.stdout:
        print("The golden episode did not run.", file=sys.stderr)
        return 1
    print("Golden episode: passed." + (f" Its files are in {args.out}." if args.out else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
