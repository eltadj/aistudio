"""Quality control and repairs: a clip put together from a repair (M6, ADR 0016).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0013_repairs.up.sql")


def downgrade() -> None:
    _run("0013_repairs.down.sql")
