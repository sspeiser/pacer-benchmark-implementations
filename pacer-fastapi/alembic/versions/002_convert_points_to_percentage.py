"""convert points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-07-31 00:00:00.000000

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | None = None
depends_on: str | None = None

# Divisors: maps test running_number -> max points for that test
POINT_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    connection = op.get_bind()

    # Check if percentage column already exists (idempotent)
    columns = [col["name"] for col in sa.inspect(connection).get_columns("test_results")]

    if "percentage" in columns and "points" not in columns:
        # Already migrated, skip
        return

    # Step 1: Add the new percentage column (nullable Float)
    if "percentage" not in columns:
        op.add_column(
            "test_results",
            sa.Column("percentage", sa.Float(), nullable=True),
        )

    # Step 2: Convert existing data using test-specific divisors.
    # This joins test_results -> test_registrations -> tests to get the
    # running_number for each result's test, then divides by the divisor.
    if "points" in columns:
        _convert_points_to_percentage(connection)

        # Step 3: Drop the old points column (Alembic handles SQLite recreation)
        op.drop_column("test_results", "points")


def downgrade() -> None:
    connection = op.get_bind()
    columns = [col["name"] for col in sa.inspect(connection).get_columns("test_results")]

    if "points" not in columns:
        # Add back points column with placeholder values
        op.add_column(
            "test_results",
            sa.Column("points", sa.Integer(), nullable=True),
        )


def _convert_points_to_percentage(connection: sa.Connection) -> None:
    """Convert existing test result points to percentages using test divisors."""
    metadata = sa.MetaData()
    metadata.reflect(bind=connection)

    test_results = metadata.tables["test_results"]
    test_registrations = metadata.tables["test_registrations"]
    tests = metadata.tables["tests"]

    # Fetch all rows that need conversion (non-null points)
    stmt = sa.select(
        test_results.c.id,
        test_results.c.points,
        tests.c.running_number,
    ).select_from(
        test_results
        .join(test_registrations, test_results.c.test_registration_id == test_registrations.c.id)
        .join(tests, test_registrations.c.test_id == tests.c.id)
    )

    rows = connection.execute(stmt).fetchall()

    bulk_updates = []
    for row in rows:
        result_id = row[0]
        points = row[1]
        running_number = row[2]

        # Skip null points (ungraded results)
        if points is None:
            continue

        # Check test number is in our known range
        if running_number not in POINT_DIVISORS:
            print(
                f"WARNING: test_result id={result_id} has test number {running_number} "
                f"(outside 1-6) — leaving unconverted for manual review"
            )
            continue

        divisor = POINT_DIVISORS[running_number]
        percentage = (points / divisor) * 100.0

        # Surface out-of-range values as warnings but do NOT clamp
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: test_result id={result_id} points={points} "
                f"(test #{running_number}, divisor {divisor}) converts to {percentage}% — "
                f"outside 0-100 range, data quality issue"
            )

        bulk_updates.append({"id": result_id, "percentage": percentage})

    # Apply all updates in a single transaction
    if bulk_updates:
        table = test_results
        for update in bulk_updates:
            update_stmt = sa.update(table).where(
                table.c.id == update["id"]
            ).values(percentage=update["percentage"])
            connection.execute(update_stmt)
        connection.commit()
