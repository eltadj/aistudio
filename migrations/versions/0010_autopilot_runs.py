"""Autopilot runs, and what they spend (L2-09, ADR 0012).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0010_autopilot_runs.up.sql")


def downgrade() -> None:
    _run("0010_autopilot_runs.down.sql")
