"""The montage of an episode, as a person makes it (TM-01, ADR 0026).

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0020_film_edits.up.sql")


def downgrade() -> None:
    _run("0020_film_edits.down.sql")
