"""Making an episode: shots of generations, keys of takes, state of a build (M5, ADR 0014).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0012_episode_build.up.sql")


def downgrade() -> None:
    _run("0012_episode_build.down.sql")
