"""Convert test result points to percentage score

Revision ID: 002
Revises: 001
Create Date: 2026-08-17 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.services.score import apply_points_to_score_migration

    # Idempotent: safe against old-shape data, partially applied data, and
    # already-migrated data.
    apply_points_to_score_migration(op.get_bind())


def downgrade() -> None:
    from sqlalchemy import inspect, text

    conn = op.get_bind()
    inspector = inspect(conn)
    if not inspector.has_table("test_results"):
        return

    columns = {column["name"] for column in inspector.get_columns("test_results")}
    if "score" in columns and "points" not in columns:
        conn.execute(text("ALTER TABLE test_results ADD COLUMN points FLOAT"))
        conn.execute(text("UPDATE test_results SET points = score WHERE score IS NOT NULL"))
        conn.execute(text("ALTER TABLE test_results DROP COLUMN score"))
