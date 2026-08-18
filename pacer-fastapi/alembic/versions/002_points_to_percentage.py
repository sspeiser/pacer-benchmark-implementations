"""Points to percentage

Converts test_results.points (unscaled integer points) to a stored 0-100
percentage, then drops the legacy points column.

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

from app.services.points_migration import POINTS_SCALE, convert_points_to_percentage

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "test_results" not in inspector.get_table_names():
        return

    columns = {c["name"] for c in inspector.get_columns("test_results")}

    if "percentage" not in columns:
        op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

        if "points" in columns:
            convert_points_to_percentage(bind)
        # If points is already gone there is nothing to convert from; the
        # percentage column simply starts out empty.
    # Idempotent: if both columns are present (e.g. an earlier partial run),
    # the data has already been moved and we only reconcile the schema.
    if "points" in columns and "percentage" in columns:
        op.drop_column("test_results", "points")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "test_results" not in inspector.get_table_names():
        return

    columns = {c["name"] for c in inspector.get_columns("test_results")}

    if "points" not in columns:
        op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

        if "percentage" in columns:
            # Best effort: convert back using the known scales. Values outside
            # the 0-100 range or on unknown test numbers cannot be converted
            # back exactly and are left NULL.
            rows = bind.execute(
                sa.text(
                    """
                    SELECT tr.id, tr.percentage, t.running_number
                    FROM test_results tr
                    JOIN test_registrations reg ON reg.id = tr.test_registration_id
                    LEFT JOIN tests t ON t.id = reg.test_id
                    """
                )
            ).all()
            for row in rows:
                    if row.percentage is None:
                        continue
                    divisor = POINTS_SCALE.get(row.running_number)
                    if divisor is None or not (0.0 <= row.percentage <= 100.0):
                        continue
                    bind.execute(
                        sa.text("UPDATE test_results SET points = :pts WHERE id = :id"),
                        {"pts": int(round(row.percentage * divisor / 100.0)), "id": row.id},
                    )
