"""How the model of a clip works for it (ST-51, ADR 0024).

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0018_clip_manner.up.sql")


def downgrade() -> None:
    _run("0018_clip_manner.down.sql")
