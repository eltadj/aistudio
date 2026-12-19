"""Link cost_ledger settlements and releases to their reservation (ADR 0003).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0003_cost_ledger_reservations.up.sql")


def downgrade() -> None:
    _run("0003_cost_ledger_reservations.down.sql")
