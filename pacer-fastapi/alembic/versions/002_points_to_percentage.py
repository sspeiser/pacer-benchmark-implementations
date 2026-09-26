"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-15 00:00:00.000000

One-time migration that converts the integer 'points' column on test_results
to a floating-point 'percentage' column, applying the historical divisor for
each test's running_number:

    Test 1 → divisor 60
    Test 2 → divisor 60
    Test 3 → divisor 30
    Test 4 → divisor 60
    Test 5 → divisor 60
    Test 6 → divisor 30

Rows whose test falls outside 1-6 are left unconverted (original points value
is preserved in the new percentage column).  The conversion formula is:

    percentage = points / divisor * 100

Results that convert to a value outside [0, 100] are NOT clamped; the raw
converted value is stored and a warning is printed so the data quality issue
can be reviewed manually.

Idempotent: running this migration again on an already-migrated database is a
no-op (the 'points' column will no longer exist).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Historical divisors by test running_number
DIVISORS = {1: 60.0, 2: 60.0, 3: 30.0, 4: 60.0, 5: 60.0, 6: 30.0}


def upgrade() -> None:
    conn = op.get_bind()

    # Check if points column exists (idempotent — skip if already migrated)
    has_points = False
    result = conn.execute(
        sa.text(
            "SELECT name FROM pragma_table_info('test_results') WHERE name='points'"
        )
    )
    if result.fetchone():
        has_points = True

    if not has_points:
        # Already migrated — nothing to do
        return

    # Step 1: Read existing test_results with the test's running_number via joins.
    select_sql = sa.text("""
        SELECT tr.id, tr.points, t.running_number
        FROM test_results tr
        JOIN test_registrations reg ON tr.test_registration_id = reg.id
        JOIN tests t ON reg.test_id = t.id
    """)

    rows = conn.execute(select_sql).fetchall()

    # Step 2: Add new nullable percentage column
    op.add_column("test_results", sa.Column(
        "percentage", sa.Float(), nullable=True
    ))

    # Step 3: Convert existing values
    warnings: list[str] = []

    for row_id, points, running_number in rows:
        if points is None:
            continue

        divisor_rowid: int | None = running_number

        if divisor_rowid not in DIVISORS:
            # Test number outside known range 1-6 — leave unconverted
            warnings.append(
                f"Row {row_id}: test running_number {divisor_rowid} has no "
                f"known scale — keeping original value {points}"
            )
            conn.execute(
                sa.text("UPDATE test_results SET percentage = :val WHERE id = :id"),
                {"val": float(points), "id": row_id},
            )
            continue

        divisor = DIVISORS[divisor_rowid]
        converted = points / divisor * 100.0

        if (converted < 0 or converted > 100):
            warnings.append(
                f"Row {row_id}: test #{running_number} points={points} "
                f"divisor={divisor} → percentage={converted:.2f} is outside "
                f"[0,100] — storing unclamped value"
            )

        conn.execute(
            sa.text("UPDATE test_results SET percentage = :val WHERE id = :id"),
            {"val": converted, "id": row_id},
        )

    for w in warnings:
        print(f"[migration warning] {w}")

    # Step 4: Drop old points column (rename effectively)
    op.drop_column("test_results", "points")


def downgrade() -> None:
    conn = op.get_bind()

    # Check if percentage column exists (skip if already downgraded)
    has_percentage = False
    result = conn.execute(
        sa.text(
            "SELECT name FROM pragma_table_info('test_results') WHERE name='percentage'"
        )
    )
    if not result.fetchone():
        return

    # Add points column back (we lose precision by converting percentage → int)
    op.add_column("test_results", sa.Column(
        "points", sa.Integer(), nullable=True
    ))

    # Try to reverse conversion for rows with known divisors.
    # This is lossy because we don't know the original divisor per row anymore,
    # so we just round percentage back to int as an approximation.
    op.execute(sa.text(
        "UPDATE test_results SET points = ROUND(percentage) WHERE percentage IS NOT NULL"
    ))

    op.drop_column("test_results", "percentage")
