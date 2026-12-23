"""Telling the characters of a universe apart, learned from kept clips (M9-04, ADR 0019).

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0016_identity_heads.up.sql")


def downgrade() -> None:
    _run("0016_identity_heads.down.sql")
