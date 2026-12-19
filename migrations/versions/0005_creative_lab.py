"""Creative Lab and unified generations (L1-01, ADR 0004).

Drafts in `entities`, entity profiles, explorations, generations and their outputs; a take
becomes the production view of a generation.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0005_creative_lab.up.sql")


def downgrade() -> None:
    _run("0005_creative_lab.down.sql")
