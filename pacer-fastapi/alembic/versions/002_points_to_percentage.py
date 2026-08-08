"""Test results: points -> percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-08 00:00:00.000000

Converts every existing test result from its raw points value to a percentage
(0-100) using the historical scale for the test's position within its course,
then renames the column from ``points`` to ``percentage``.

Rules:
- Results without a score stay null.
- Results on test numbers outside 1-6 have no known scale: they are left
  unconverted and reported on stderr for manual review.
- Results whose converted value falls outside 0-100 are stored as computed
  (not clamped) and reported on stderr for manual review.

Safe to run against a database that already has the new schema (no-op).
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.services.test_results_migration import convert_points_to_percentage

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()

    columns = {col["name"] for col in sa.inspect(bind).get_columns("test_results")}
    if "points" not in columns:
        # Already in the new shape (e.g. applied earlier); nothing to do.
        return

    convert_points_to_percentage(bind)

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="percentage",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
            nullable=True,
        )


def downgrade() -> None:
    # Values are already percentages; the original unscaled points cannot be
    # recovered, so this is a best-effort schema-only reversal.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage",
            new_column_name="points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=True,
            nullable=True,
        )
