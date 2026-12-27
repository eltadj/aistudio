"""A published episode sent to the networks (D-01, ADR 0025).

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0019_distribution.up.sql")


def downgrade() -> None:
    _run("0019_distribution.down.sql")
