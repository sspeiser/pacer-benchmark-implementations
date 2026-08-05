"""Convert test results from points to percentage

Revision ID: 002
Revises: 001
Create Date: 2025-01-01 00:00:00.000000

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

# Divisor map: test running_number (sequence within course) → max points
DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    # Step 1: Add new column (allow null during migration)
    op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))

    # Step 2: Convert existing points → percentage using test's running_number
    # Do this via raw SQL to handle all rows safely on SQLite
    conn = op.get_bind()

    # Join test_results → test_registrations → tests to get running_number
    results = conn.execute(
        sa.text("""
            SELECT tr.id as result_id, t.running_number, tr.points
            FROM test_results tr
            JOIN test_registrations reg ON tr.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            WHERE tr.points IS NOT NULL
        """)
    ).fetchall()

    warned_rows: list[str] = []

    for result_id, running_number, points in results:
        if running_number not in DIVISORS:
            # Unknown test number — apply formula anyway, store what comes out, warn
            pct = float(points)  # no divisor applies, just cast
            warned_rows.append(
                f"test_result.id={result_id}: unknown test running_number={running_number}, "
                f"points={points} → score={pct} (no divisor applied)"
            )
        else:
            divisor = DIVISORS[running_number]
            pct = (points / divisor) * 100.0

        # Store the converted value
        conn.execute(
            sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
            {"score": pct, "id": result_id},
        )

    # Step 3: Drop old column
    op.drop_column("test_results", "points")

    # Step 4: Print warnings for review
    if warned_rows:
        print("=" * 70)
        print("⚠  POINTS→PERCENTAGE MIGRATION WARNINGS")
        print("=" * 70)
        for w in warned_rows:
            print(f"  WARNING: {w}")
        print("=" * 70)

    # Print summary info (for out-of-range values we also logged)
    conn2 = op.get_bind()
    out_of_range = conn2.execute(
        sa.text("SELECT id, score FROM test_results WHERE score < 0 OR score > 100")
    ).fetchall()

    if out_of_range:
        print("=" * 70)
        print("⚠  OUT-OF-RANGE SCORES (not clamped — review these rows)")
        print("=" * 70)
        for row_id, score_val in out_of_range:
            print(f"  WARNING: test_result.id={row_id} has score={score_val} (outside 0-100)")
        print("=" * 70)


def downgrade() -> None:
    # Reverse the migration — can't perfectly convert back without original scale,
    # but restore structure
    op.add_column(
        "test_results",
        sa.Column("points", sa.Integer(), nullable=True),
    )
    # Set points to NULL since we lossily converted (or set integer part of score)
    op.drop_column("test_results", "score")
