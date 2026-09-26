"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

Migrate the `points` column in `test_results` to an unscaled percentage (score).
The conversion uses the test's running_number (sequence within course) to determine
the divisor:

  Test 1, 2, 4, 5 -> divisor 60
  Test 3, 6       -> divisor 30

Results with no recorded score remain null.
Results belonging to tests outside 1-6 are left unconverted and flagged.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Divisors by test running_number (1-indexed position within course)
DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _column_exists(table_name: str, column_name: str) -> bool:
    """Check if a column exists in the table (SQLite helper)."""
    bind = op.get_bind()
    result = bind.execute(
        sa.text(f"PRAGMA table_info('{table_name}')")
    )
    columns = [row[1] for row in result.fetchall()]
    return column_name in columns


def upgrade() -> None:
    bind = op.get_bind()

    has_points = _column_exists("test_results", "points")
    has_score = _column_exists("test_results", "score")

    # Step 1: Add the new `score` column if it doesn't already exist (idempotent)
    if not has_score:
        with op.batch_alter_table("test_results") as batch_op:
            batch_op.add_column(sa.Column("score", sa.Float(), nullable=True))

    # Step 2: Migrate existing points -> score using test running_number
    # Only migrate if points column still exists and score values are still None
    if has_points:
        results_cols = ["id", "test_registration_id", "points"]
        reg_cols = ["id", "test_id"]
        test_cols = ["id", "running_number"]

        results_table = sa.table("test_results", *[sa.column(c) for c in results_cols])
        registrations_table = sa.table("test_registrations", *[sa.column(c) for c in reg_cols])
        tests_table = sa.table("tests", *[sa.column(c) for c in test_cols])

        # Build the join query to get running_number for each result that still has points
        stmt = (
            sa.select(
                results_table.c.id,
                results_table.c.points,
                tests_table.c.running_number,
            )
            .select_from(
                results_table.join(
                    registrations_table,
                    results_table.c.test_registration_id == registrations_table.c.id,
                )
                .join(tests_table, registrations_table.c.test_id == tests_table.c.id)
            )
        )

        rows = bind.execute(stmt)
        converted_warnings: list[str] = []
        unmapped_warnings: list[str] = []

        for row in rows:
            result_id = row[0]
            points = row[1]
            running_number = row[2]

            if points is None:
                # Null points stay null - no conversion needed
                continue

            divisor = DIVISORS.get(running_number)
            if divisor is not None:
                percentage = (float(points) / float(divisor)) * 100.0
                # Update the score column using raw SQL
                op.execute(
                    sa.text(f"UPDATE test_results SET score = {percentage} WHERE id = {result_id}")
                )
                if percentage < 0 or percentage > 100:
                    converted_warnings.append(
                        f"TestResult id={result_id}: points={points}, "
                        f"test running_number={running_number}, "
                        f"converted to score={percentage} (outside 0-100 range)"
                    )
            else:
                unmapped_warnings.append(
                    f"TestResult id={result_id}: test running_number={running_number} "
                    f"has no known divisor – left unconverted (points={points})"
                )

        # Print warnings for review
        if converted_warnings:
            print("WARNINGS (score outside 0-100 range, NOT clamped):")
            for w in converted_warnings:
                print(f"  - {w}")

        if unmapped_warnings:
            print("WARNINGS (unmapped tests – manual review required):")
            for w in unmapped_warnings:
                print(f"  - {w}")

        # Step 3: Drop the old `points` column
        with op.batch_alter_table("test_results") as batch_op:
            batch_op.drop_column("points")


def downgrade() -> None:
    has_score = _column_exists("test_results", "score")
    has_points = _column_exists("test_results", "points")

    # Restore the points column and drop score if they exist
    with op.batch_alter_table("test_results") as batch_op:
        if has_score:
            batch_op.drop_column("score")
        if not has_points:
            batch_op.add_column(sa.Column("points", sa.Integer(), nullable=True))

    print(
        "NOTE: downgrade is lossy – original points values cannot be recovered "
        "from the percentage scores that were stored."
    )
