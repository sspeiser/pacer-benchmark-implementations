"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-01-01 00:00:00.000000

This migration:
1. Converts existing points values to percentages based on test running_number scale:
   - Tests 1, 2, 4, 5 were scored out of 60
   - Tests 3, 6 were scored out of 30
2. Renames the column from 'points' to 'percentage' and changes type from INTEGER to REAL
3. Leaves null values as null (not yet graded)
4. Warns about results with unknown test numbers or out-of-range converted values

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
    # Divisors per test running_number (position within course)
    DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    # Check if this migration has already been applied (column is already 'percentage')
    inspector = sa.inspect(op.get_bind())
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "percentage" in columns:
        # Migration already applied - idempotent
        return

    print("Running points-to-percentage migration...")

    # Use raw SQL via the connection to do the data transformation
    bind = op.get_bind()
    
    results_to_update = bind.execute(
        sa.text("""
            SELECT tr.id, tesr.points, t.running_number
            FROM test_registrations tr
            JOIN tests t ON tr.test_id = t.id
            LEFT JOIN test_results tesr ON tr.id = tesr.test_registration_id
            WHERE tesr.id IS NOT NULL
        """)
    ).fetchall()

    warnings: list[str] = []
    updates: list[tuple[float | None, int]] = []

    for row in results_to_update:
        result_id = row[0]
        points = row[1]
        running_number = row[2]

        if points is None:
            # Leave null scores as null
            updates.append((None, result_id))
            continue

        divisor = DIVISORS.get(running_number)
        if divisor is None:
            # Unknown test number - cannot convert, leave unconverted and warn
            warnings.append(
                f"TestResult {result_id}: test running_number {running_number} has no known scale. "
                f"Points {points} left unconverted for manual review."
            )
            updates.append((float(points), result_id))
            continue

        percentage = points / divisor * 100.0

        # Check if the converted value is outside 0-100 (data quality issue)
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"TestResult {result_id}: converted to {percentage:.2f}% (outside 0-100 range). "
                f"Original points={points}, test running_number={running_number}. "
                f"Stored as-is without clamping — data quality issue."
            )

        updates.append((percentage, result_id))

    # Apply all updates using raw SQL statements (op.bind is a connection)
    for pct, result_id in updates:
        if pct is None:
            bind.execute(
                sa.text("UPDATE test_results SET points = NULL WHERE id = :rid").bindparams(rid=result_id)
            )
        else:
            bind.execute(
                sa.text("UPDATE test_results SET points = :pct WHERE id = :rid").bindparams(pct=pct, rid=result_id)
            )

    # Print warnings if any
    for w in warnings:
        print(f"WARNING: {w}")

    # Now rename column from 'points' to 'percentage' and change type
    # SQLite doesn't support ALTER COLUMN directly, so we rebuild the table
    
    metadata = sa.MetaData()
    old_table = sa.Table("test_results", metadata, autoload_with=bind)
    
    column_defs = []
    for col in old_table.columns:
        if col.name == "points":
            # Replace with percentage column of type REAL
            new_col = sa.Column("percentage", sa.Float(), nullable=True)
            column_defs.append(new_col)
        else:
            column_defs.append(sa.Column(col.name, col.type, nullable=col.nullable))

    # Create temp table
    op.create_table("_test_results_new", *column_defs)

    # Copy data (points -> percentage)
    op.execute("""
        INSERT INTO _test_results_new 
        SELECT id, test_registration_id, attended, points AS percentage, passed, notes, recorded_at, recorded_by_id 
        FROM test_results
    """)

    # Drop old and rename new
    op.drop_table("test_results")
    op.rename_table("_test_results_new", "test_results")


def downgrade() -> None:
    """Reverse the migration: revert percentage back to points."""
    inspector = sa.inspect(op.get_bind())
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "percentage" not in columns:
        return  # Nothing to downgrade

    bind = op.get_bind()
    
    metadata = sa.MetaData()
    old_table = sa.Table("test_results", metadata, autoload_with=bind)
    
    column_defs = []
    for col in old_table.columns:
        if col.name == "percentage":
            new_col = sa.Column("points", sa.Integer(), nullable=True)
            column_defs.append(new_col)
        else:
            column_defs.append(sa.Column(col.name, col.type, nullable=col.nullable))

    op.create_table("_test_results_new", *column_defs)

    # Cast percentage back to integer (loses precision but closest we can do)
    op.execute("""
        INSERT INTO _test_results_new 
        SELECT id, test_registration_id, attended, CAST(percentage AS INTEGER) AS points, passed, notes, recorded_at, recorded_by_id 
        FROM test_results
    """)

    op.drop_table("test_results")
    op.rename_table("_test_results_new", "test_results")
