"""A vector per image, whatever it is used for (L2-04, ADR 0009).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(name: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text())


def upgrade() -> None:
    _run("0009_asset_embeddings.up.sql")


def downgrade() -> None:
    _run("0009_asset_embeddings.down.sql")
