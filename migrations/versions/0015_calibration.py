"""How sure to be of a clip, learned from the decisions of a person (M9-05, ADR 0019).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0015_calibration.up.sql")


def downgrade() -> None:
    _run("0015_calibration.down.sql")
