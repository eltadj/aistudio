"""The stage of a place: its grey model as data (M9-01, ADR 0018).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0014_stage_scenery.up.sql")


def downgrade() -> None:
    _run("0014_stage_scenery.down.sql")
