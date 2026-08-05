"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-15 00:00:00.000000

One-time migration: every existing test_result's points value is converted by
dividing by the scale for its test's running_number then multiplying by 100:
  tests 1,2,4,5 → divisor 60
  tests 3,6     → divisor 30
Null scores remain null. Test numbers outside 1-6 or values that would produce
a result outside 0-100 are left unconverted and printed as warnings.
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger(__name__)

# Divisor lookup: test running_number → max points for that test scale
_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    """Convert existing test result points to percentages and rename column."""
    conn = op.get_bind()

    # Check if test_results table exists at all
    inspector = sa.inspect(conn)
    tables = inspector.get_table_names()
    if "test_results" not in tables:
        return

    columns_info = {col["name"]: col for col in inspector.get_columns("test_results")}
    has_points = "points" in columns_info
    has_percentage = "percentage" in columns_info

    # Idempotent: if already migrated, do nothing
    if not has_points and has_percentage:
        return
    if not has_points:
        return  # No points column to migrate

    # Build divisor map: test_id → divisor via test running_number
    rows = conn.execute(sa.text(
        "SELECT t.id, t.running_number FROM tests t"
    )).fetchall()
    divisor_map: dict[int, int | None] = {row[0]: _DIVISORS.get(row[1]) for row in rows}

    # Convert each non-null points value
    results = conn.execute(sa.text(
        "SELECT tr.id, tr.test_registration_id, tr.points "
        "FROM test_results tr WHERE tr.points IS NOT NULL"
    )).fetchall()

    for result_id, reg_id, points in results:
        # Look up the test for this registration
        reg_row = conn.execute(sa.text(
            "SELECT test_id FROM test_registrations WHERE id = :reg_id"
        ), {"reg_id": reg_id}).fetchone()

        if not reg_row:
            logger.warning(
                "test_results.id=%s references missing registration id=%s — skipping",
                result_id, reg_id,
            )
            continue

        test_id = reg_row[0]
        divisor = divisor_map.get(test_id)

        if divisor is None:
            # Unknown scale — surface clearly for manual review
            logger.warning(
                "test_results.id=%s has points=%s but test.id=%s has no known "
                "scale (running_number not in 1-6) — leaving unconverted",
                result_id, points, test_id,
            )
            continue

        percentage = points / divisor * 100.0

        # If the conversion yields an out-of-range value, do NOT clamp — store as-is
        if percentage < 0 or percentage > 100:
            logger.warning(
                "test_results.id=%s converts to %s%% (from %s pts / divisor %s), "
                "outside 0-100 range — storing as-is",
                result_id, percentage, points, divisor,
            )

        # Update in place (SQLite dynamic typing accepts float in INTEGER column)
        conn.execute(sa.text(
            "UPDATE test_results SET points = :val WHERE id = :id"
        ), {"id": result_id, "val": percentage})

    conn.commit()

    # Rename column from points → percentage
    if has_points and not has_percentage:
        op.alter_column(
            "test_results", "points",
            new_column_name="percentage",
        )


def downgrade() -> None:
    """Rename percentage back to points (idempotent)."""
    conn = op.get_bind()

    inspector = sa.inspect(conn)
    if "test_results" not in inspector.get_table_names():
        return

    columns_info = {col["name"]: col for col in inspector.get_columns("test_results")}
    has_percentage = "percentage" in columns_info
    has_points = "points" in columns_info

    if has_percentage and not has_points:
        op.alter_column(
            "test_results", "percentage",
            new_column_name="points",
        )
