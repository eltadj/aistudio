"""Seed the "Moon Laundromat" demo universe, then print a few canon queries.

    uv run python scripts/seed_demo_universe.py [--file config/demo/moon_laundromat.yaml]

Only DATABASE_URL is needed (from the environment or .env). Seeding twice is a no-op.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from studio_core.db.session import Database
from studio_core.ir import end_of_episode
from studio_core.ledger.projections import Projector
from studio_core.ledger.seed import load_spec, seed_universe
from studio_core.settings import DatabaseSettings

DEFAULT_FILE = Path("config/demo/moon_laundromat.yaml")


async def run(path: Path, database_url: str) -> int:
    spec = load_spec(path)
    db = Database(database_url, pool_size=2)
    try:
        async with db.session() as session:
            result = await seed_universe(session, spec)
        verb = "created" if result.created else "already present"
        print(f"universe {spec.universe.slug} ({result.universe_id}): {verb}")
        if result.created:
            print(f"  {result.entities} entities, {result.events} events, {result.rules} rules")
        ids = spec.ids()
        async with db.session() as session:
            projector = Projector(session)
            for episode in (11, 12):
                mira = await projector.entity_state(
                    result.universe_id, ids["character:mira"], at=end_of_episode(episode)
                )
                marks = [f"{c.condition} ({c.side} {c.body_part})" for c in mira.visible_conditions]
                print(f"  Mira at the end of ep. {episode}: {', '.join(marks) or 'no condition'}")
            world = await projector.world(result.universe_id)
            threads = ", ".join(t.thread_id for t in world.open_threads()) or "none"
            print(f"  open threads: {threads}")
    finally:
        await db.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    parser.add_argument("--database-url", default=None, help="defaults to DATABASE_URL")
    args = parser.parse_args(argv)
    url = args.database_url or DatabaseSettings().database_url  # type: ignore[call-arg]
    return asyncio.run(run(args.file, url))


if __name__ == "__main__":
    sys.exit(main())
