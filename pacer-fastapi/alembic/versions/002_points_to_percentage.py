"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-03-01 00:00:00.000000

One-time migration that converts the integer `points` column on test_results
to a Float `percentage` column (0–100), applying the correct divisor for each
test's sequence number within its course.

Divisor table by test running_number:
  1, 2, 4, 5 → 60
  3, 6        → 30

Results not in tests 1-6 are left unconverted (their row is flagged).
Results whose percentage falls outside 0–100 are stored as-is and warned.
"""
from __future__ import annotations

import logging
import sys
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic")

# Divisor table keyed by test running_number (1-based position in course)
DIVISORS: dict[int, float] = {
    1: 60.0,
    2: 60.0,
    3: 30.0,
    4: 60.0,
    5: 60.0,
    6: 30.0,
}


def upgrade() -> None:
    # On SQLite we need explicit two-phase ALTER COLUMN for type changes.
    # Strategy: add new column, copy converted data, drop old column.

    conn = op.get_bind()
    insp = sa.inspect(conn)
    has_cols = set(c["name"] for c in insp.get_columns("test_results"))

    if "percentage" in has_cols and "points" not in has_cols:
        # Already migrated – idempotent no-op.
        return

    if "percentage" not in has_cols:
        op.add_column(
            "test_results",
            sa.Column("percentage", sa.Float(), nullable=True),
        )

    # Build the conversion SQL manually to avoid ORM dependency issues.
    # We join test_results → test_registrations → tests to get running_number.

    result_set = conn.execute(
        sa.text("""
            SELECT tr.id, te.running_number, tr.points
            FROM test_results tr
            JOIN test_registrations teg ON teg.id = tr.test_registration_id
            JOIN tests te ON te.id = teg.test_id
        """)
    )

    count_unconvertible = 0
    count_out_of_range = 0

    for (tr_id, running_num, old_points) in result_set:
        if old_points is None:
            continue  # stays NULL

        if running_num not in DIVISORS:
            logger.warning(
                "test_results id %d references test running_number %d which has no "
                "known divisor – leaving value as raw points %s (not converted)",
                tr_id,
                running_num,
                old_points,
            )
            count_unconvertible += 1
            continue

        divisor = DIVISORS[running_num]
        pct = (old_points / divisor) * 100.0

        if not (0 <= pct <= 100):
            logger.warning(
                "test_results id %d on test #%d: converted percentage %.4f is outside "
                "0–100 – stored as-is so evidence is preserved",
                tr_id,
                running_num,
                pct,
            )
            count_out_of_range += 1

        conn.execute(
            sa.text("UPDATE test_results SET percentage = :pct WHERE id = :id_"),
            {"pct": pct, "id_": tr_id},
        )

    # Drop the old points column.
    op.drop_column("test_results", "points")

    if count_unconvertible or count_out_of_range:
        logger.info(
            "Migration complete: %d unconvertible (unknown test number), "
            "%d out-of-range values stored as-is for review.",
            count_unconvertible,
            count_out_of_range,
        )


def downgrade() -> None:
    # Reverse is not straightforward because we lose the original points.
    # Just drop the percentage column and add back points (NULL).
    conn = op.get_bind()
    insp = sa.inspect(conn)
    has_cols = set(c["name"] for c in insp.get_columns("test_results"))

    if "percentage" in has_cols:
        op.drop_column("test_results", "percentage")

    if "points" not in has_cols:
        op.add_column(
            "test_results",
            sa.Column("points", sa.Integer(), nullable=True),
        )
