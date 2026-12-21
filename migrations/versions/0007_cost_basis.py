"""Basis of ledger amounts, adjustments, provider billing of a generation (ST-12, ADR 0006).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0007_cost_basis.up.sql")


def downgrade() -> None:
    _run("0007_cost_basis.down.sql")
