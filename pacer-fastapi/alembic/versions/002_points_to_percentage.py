"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-07-31 00:00:00.000000

This migration converts the `points` column in `test_results` from integer points
to a percentage (0-100) by dividing by the scale for each test's running number:
- Tests 1, 2, 4, 5 divide by 60
- Tests 3, 6 divide by 30

The conversion is idempotent — if already applied, it does nothing.
Values outside 0-100 after conversion are flagged with a warning but preserved.
Unknown test numbers (outside 1-6) are left unconverted with a warning.
"""
from __future__ import annotations

import sys
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Convert points to percentage and rename the column."""
    
    # Check if this migration has already been applied (idempotency)
    inspector = sa.inspect(op.get_bind())
    columns = [c["name"] for c in inspector.get_columns("test_results")]
    if "percentage" in columns:
        print("=== Migration already applied. Skipping. ===", file=sys.stderr)
        return

    bind = op.get_bind()
    
    print("\n=== Migration: Converting points to percentage ===", file=sys.stderr)

    # Identify test results that need conversion and log warnings for quality issues
    known_divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}
    
    result = op.get_bind().execute(
        sa.text("""
            SELECT tr.id, CAST(tr.points AS REAL), t.running_number
            FROM test_results tr
            JOIN test_registrations reg ON tr.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            WHERE tr.points IS NOT NULL
        """)
    )
    
    for row in result.fetchall():
        result_id, points, running_number = row
        if running_number not in known_divisors:
            print(
                f"WARNING: Test result id={result_id} has unknown test number "
                f"{running_number} — skipping conversion.", file=sys.stderr
            )
            continue
        percentage = points / known_divisors[running_number] * 100
        if not (0 <= percentage <= 100):
            print(
                f"WARNING: Test result id={result_id} (points={points}, "
                f"test #{running_number}) converts to {percentage:.2f}%, "
                f"outside 0-100. Value preserved for review.", file=sys.stderr
            )

    # Step 1: Update points to percentage in-place using correlated subquery
    op.execute(
        """
        UPDATE test_results
        SET points = points * 100.0 / (
            SELECT CASE t.running_number
                WHEN 1 THEN 60.0
                WHEN 2 THEN 60.0
                WHEN 3 THEN 30.0
                WHEN 4 THEN 60.0
                WHEN 5 THEN 60.0
                WHEN 6 THEN 30.0
            END
            FROM test_registrations reg
            JOIN tests t ON reg.test_id = t.id
            WHERE reg.id = test_results.test_registration_id
        )
        WHERE points IS NOT NULL
          AND (
              SELECT t.running_number
              FROM test_registrations reg
              JOIN tests t ON reg.test_id = t.id
              WHERE reg.id = test_results.test_registration_id
          ) IN (1, 2, 3, 4, 5, 6)
        """
    )

    print("=== Conversion complete ===", file=sys.stderr)

    # Step 2: Recreate table with renamed column 
    # We do everything in a transaction via batch operations
    
    # Drop any leftover temp tables from prior failed runs
    try:
        op.drop_table("test_results_tmp")
    except Exception:
        pass
    
    # Create new table (will be populated next)
    op.execute("""
        CREATE TABLE test_results_tmp (
            id INTEGER NOT NULL,
            test_registration_id INTEGER NOT NULL,
            attended BOOLEAN DEFAULT '0' NOT NULL,
            percentage REAL,
            passed BOOLEAN,
            notes TEXT DEFAULT '' NOT NULL,
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(recorded_by_id) REFERENCES users(id),
            FOREIGN KEY(test_registration_id) REFERENCES test_registrations(id),
            UNIQUE(test_registration_id)
        )
    """)

    # Copy data - points column now holds the percentage value for converted rows
    op.execute("""
        INSERT INTO test_results_tmp 
        SELECT id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id
        FROM test_results
    """)

    # Drop original table and rename temp to real name
    op.drop_table("test_results")
    op.execute("ALTER TABLE test_results_tmp RENAME TO test_results")

    print("=== Column renamed from 'points' to 'percentage' (Float) ===", file=sys.stderr)


def downgrade() -> None:
    """Cannot reliably reverse this migration."""
    raise sa.exc.InvalidRequestError(
        "Rollback of points-to-percentage migration is not supported."
    )
