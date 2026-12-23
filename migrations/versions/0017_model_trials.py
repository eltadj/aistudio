"""Each video model filmed on the same few shots (M9-07, ADR 0020).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0017_model_trials.up.sql")


def downgrade() -> None:
    _run("0017_model_trials.down.sql")
