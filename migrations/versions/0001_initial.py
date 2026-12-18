"""Initial schema: canon, production, storage and lineage (docs/plan.md, section 7).

Revision ID: 0001
Revises:
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    # exec_driver_sql: the DDL is sent as-is (no bind-parameter parsing of ':' or '%').
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0001_initial.up.sql")


def downgrade() -> None:
    _run("0001_initial.down.sql")
