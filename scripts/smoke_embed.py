"""Smoke test of the DINOv2 embedder on a real Modal GPU (ticket M2-04). Costs GPU time.

    modal deploy infra/modal/embed.py
    uv run python scripts/smoke_embed.py front.png side.png other_character.png

Needs MODAL_TOKEN_ID and MODAL_TOKEN_SECRET (environment or .env). Prints the dimension
and norm of each vector and the cosine similarity of every pair: two pictures of the same
character should score clearly higher than pictures of different characters.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import math
import os
import sys
import time
from pathlib import Path

from studio_core.assets import EMBEDDING_DIM, ModalEmbedder
from studio_core.assets.embeddings import cosine
from studio_core.config import load_embedding_config


def read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                values[key.strip()] = value.strip().strip("'\"")
    return values


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument("--config-dir", type=Path, default=Path("config"))
    args = parser.parse_args()

    env = {**read_dotenv(Path(".env")), **os.environ}
    token_id, token_secret = env.get("MODAL_TOKEN_ID"), env.get("MODAL_TOKEN_SECRET")
    if not (token_id and token_secret):
        print("MODAL_TOKEN_ID and MODAL_TOKEN_SECRET are required", file=sys.stderr)
        return 2
    config = load_embedding_config(args.config_dir)
    embedder = ModalEmbedder(config, token_id=token_id, token_secret=token_secret)

    images = [p.read_bytes() for p in args.images]
    start = time.perf_counter()
    vectors = await embedder.embed(images)
    elapsed = time.perf_counter() - start
    print(f"{config.model}: {len(vectors)} image(s) in {elapsed:.1f}s (cold start included)")
    for path, v in zip(args.images, vectors, strict=True):
        norm = math.sqrt(sum(x * x for x in v))
        print(f"  {path.name}: {len(v)} dims, norm {norm:.4f}")
        if len(v) != EMBEDDING_DIM:
            print(f"  expected {EMBEDDING_DIM} dims", file=sys.stderr)
            return 1
    for (pa, va), (pb, vb) in itertools.combinations(zip(args.images, vectors, strict=True), 2):
        print(f"  cos({pa.name}, {pb.name}) = {cosine(va, vb):.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
