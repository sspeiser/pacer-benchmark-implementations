"""Convert test result points to percentages

Revision ID: 002
Revises: 001
Create Date: 2026-07-26 00:00:00.000000

Converts the `points` column in `test_results` to `score_percentage`.
Every existing row is converted by dividing points by the scale for its test's
running_number (the test's sequence position within its course), then multiplying
by 100. Rows with unmapped test numbers or out-of-range results are surfaced
with warnings and left unclamped.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | None = None
depends_on: str | None = None

# Divisor table: test running_number -> max points scale
_POINT_SCALE: dict[int, float] = {
    1: 60.0,
    2: 60.0,
    3: 30.0,
    4: 60.0,
    5: 60.0,
    6: 30.0,
}


def upgrade() -> None:
    conn = op.get_bind()

    # Check if migration already applied (idempotency)
    inspector = sa.inspect(conn)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "score_percentage" in columns and "points" not in columns:
        # Already migrated
        return

    if "score_percentage" not in columns:
        # Add new column
        op.add_column(
            "test_results",
            sa.Column("score_percentage", sa.Float(), nullable=True),
        )

    # Convert existing data
    _convert_points_to_percentages(conn)

    # Drop old column if it still exists
    if "points" in columns:
        op.drop_column("test_results", "points")


def _convert_points_to_percentages(conn) -> None:
    """Convert points to percentages for every existing test result row."""
    metadata = sa.MetaData()

    # Reflect tables needed for the join chain:
    # test_results -> test_registrations -> tests (running_number)
    test_results_table = sa.Table(
        "test_results",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_registration_id", sa.Integer, nullable=False),
        sa.Column("points", sa.Integer, nullable=True),
        sa.Column("score_percentage", sa.Float(), nullable=True),
    )
    test_registrations_table = sa.Table(
        "test_registrations",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_id", sa.Integer, nullable=False),
    )
    tests_table = sa.Table(
        "tests",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("running_number", sa.Integer, nullable=False),
    )

    # Build the join: test_results -> test_registrations -> tests
    join_tr_to_results = (
        test_registrations_table.c.id == test_results_table.c.test_registration_id
    )
    join_tests_to_reg = tests_table.c.id == test_registrations_table.c.test_id

    stmt = (
        sa.select(
            test_results_table.c.id,
            test_results_table.c.points,
            tests_table.c.running_number,
        )
        .select_from(test_results_table)
        .join(test_registrations_table, join_tr_to_results)
        .join(tests_table, join_tests_to_reg)
    )

    rows = conn.execute(stmt).fetchall()

    warning_lines: list[str] = []

    for row in rows:
        result_id = row[0]
        points = row[1]
        running_number = row[2]

        # Null score stays null
        if points is None:
            continue

        divisor = _POINT_SCALE.get(running_number)
        if divisor is None:
            # Test number outside 1-6 — no known scale
            warning_lines.append(
                f"WARNING: test_result id={result_id} references test "
                f"running_number={running_number} (no known scale) — "
                f"left unconverted (points={points})"
            )
            continue

        # Apply formula: points / divisor * 100
        percentage = (points / divisor) * 100.0

        if percentage < 0 or percentage > 100:
            warning_lines.append(
                f"WARNING: test_result id={result_id} converts to {percentage}% "
                f"(outside 0-100 range; points={points}, divisor={divisor}) — "
                f"stored without clamping"
            )

        # Update the row
        conn.execute(
            sa.update(test_results_table)
            .where(test_results_table.c.id == result_id)
            .values(score_percentage=percentage)
        )

    conn.commit()

    for line in warning_lines:
        print(line, flush=True)


def downgrade() -> None:
    # Reverse: restore `points` column and drop `score_percentage`
    inspector = sa.inspect(op.get_bind())
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "points" not in columns:
        op.add_column(
            "test_results",
            sa.Column("points", sa.Integer(), nullable=True),
        )

    # Note: reverse conversion is lossy — percentages stored as floats.
    # We don't know which test each result belongs to from test_results alone,
    # so we simply drop score_percentage and leave points as NULL.
    if "score_percentage" in columns:
        op.drop_column("test_results", "score_percentage")
