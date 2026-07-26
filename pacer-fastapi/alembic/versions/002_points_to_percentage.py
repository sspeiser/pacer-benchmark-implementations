"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-07-26 00:00:00.000000

One-time migration: converts every existing test result's points value
to a percentage (0-100) by dividing by the scale for its test's
sequence number, then multiplying by 100.

Test number -> divisor mapping:
  Tests 1, 2, 4, 5 -> divisor 60
  Tests 3, 6       -> divisor 30

Null scores remain null. Scores on unmapped tests or that convert
to values outside 0-100 are left unconverted with a warning printed.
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

logger = logging.getLogger("alembic")

# Divisor table: test running_number -> max points
DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    """Rename points column to score and convert values to percentage."""
    conn = op.get_bind()

    # Check if the test_results table has a 'points' column (old schema)
    # vs already having 'score' (already migrated). This makes it idempotent.
    inspector = sa.inspect(conn)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "score" in columns:
        # Already migrated — nothing to do
        logger.info("test_results already has 'score' column; skipping migration.")
        return

    if "points" not in columns:
        # No points column and no score column — nothing to convert
        logger.warning("test_results has neither 'points' nor 'score' column.")
        return

    # Build lookup: test_id -> running_number by querying the tests table
    tests_table = sa.table(
        "tests",
        sa.column("id", sa.Integer),
        sa.column("running_number", sa.Integer),
    )
    test_numbers: dict[int, int] = {}
    for row in conn.execute(sa.select(tests_table)):
        test_numbers[row[0]] = row[1]

    # Read all existing test results
    results_table = sa.table(
        "test_results",
        sa.column("id", sa.Integer),
        sa.column("test_registration_id", sa.Integer),
        sa.column("attended", sa.Boolean),
        sa.column("points", sa.Integer),
        sa.column("passed", sa.Boolean),
        sa.column("notes", sa.Text),
        sa.column("recorded_at", sa.DateTime),
        sa.column("recorded_by_id", sa.Integer),
    )

    rows = conn.execute(sa.select(results_table)).fetchall()

    # Convert points to percentage
    converted: dict[int, float | None] = {}  # result_id -> new score value (or None if null/unmapped)
    warnings: list[str] = []

    for row in rows:
        result_id = row[0]
        test_reg_id = row[1]
        old_points = row[3]  # points column

        if old_points is None:
            # Null stays null — no conversion needed, but still track it
            converted[result_id] = None
            continue

        # Find the test's running_number via the registration
        reg_table = sa.table(
            "test_registrations",
            sa.column("id", sa.Integer),
            sa.column("test_id", sa.Integer),
        )
        reg_result = conn.execute(
            sa.select(reg_table.c.test_id).where(reg_table.c.id == test_reg_id)
        ).fetchone()

        if reg_result is None:
            warnings.append(
                f"TestResult {result_id}: no registration found; leaving unconverted (points={old_points})"
            )
            converted[result_id] = old_points
            continue

        test_id = reg_result[0]
        running_number = test_numbers.get(test_id)

        if running_number is None:
            warnings.append(
                f"TestResult {result_id}: test {test_id} not found; leaving unconverted (points={old_points})"
            )
            converted[result_id] = old_points
            continue

        divisor = DIVISORS.get(running_number)
        if divisor is None:
            warnings.append(
                f"TestResult {result_id}: test number {running_number} has no known divisor; "
                f"leaving unconverted (points={old_points})"
            )
            converted[result_id] = old_points
            continue

        new_score = old_points / divisor * 100.0

        # Do NOT clamp — store what the formula gives
        if new_score < 0 or new_score > 100:
            warnings.append(
                f"TestResult {result_id}: converted value {new_score:.2f}% is outside 0-100 "
                f"(points={old_points}, test_number={running_number}); storing as-is"
            )

        converted[result_id] = new_score

    for w in warnings:
        logger.warning(w)

    # On SQLite, we need to rebuild the table to rename and change column type.
    # Strategy: create new table, copy data with conversion, drop old, rename new.
    op.create_table(
        "test_results_new",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("test_registration_id", sa.Integer(), nullable=False),
        sa.Column("attended", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recorded_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["test_registration_id"], ["test_registrations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("test_registration_id"),
    )

    # Copy data with conversion using SQLAlchemy 2.0 syntax
    new_table = sa.table(
        "test_results_new",
        sa.column("id", sa.Integer),
        sa.column("test_registration_id", sa.Integer),
        sa.column("attended", sa.Boolean),
        sa.column("score", sa.Float),
        sa.column("passed", sa.Boolean),
        sa.column("notes", sa.Text),
        sa.column("recorded_at", sa.DateTime),
        sa.column("recorded_by_id", sa.Integer),
    )

    all_rows = conn.execute(sa.select(results_table)).fetchall()
    for row in all_rows:
        result_id = row[0]
        score_value = converted.get(result_id)
        conn.execute(
            sa.insert(new_table).values(
                id=result_id,
                test_registration_id=row[1],
                attended=row[2],
                score=score_value,
                passed=row[4],
                notes=row[5],
                recorded_at=row[6],
                recorded_by_id=row[7],
            )
        )

    # Drop old table and rename new
    op.drop_table("test_results")
    op.rename_table("test_results_new", "test_results")


def downgrade() -> None:
    """Revert score column back to points (integer)."""
    conn = op.get_bind()

    inspector = sa.inspect(conn)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "points" in columns:
        # Already has points — nothing to do
        return

    op.create_table(
        "test_results_new",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("test_registration_id", sa.Integer(), nullable=False),
        sa.Column("attended", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("points", sa.Integer(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recorded_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["test_registration_id"], ["test_registrations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("test_registration_id"),
    )

    old_table = sa.table(
        "test_results",
        sa.column("id", sa.Integer),
        sa.column("test_registration_id", sa.Integer),
        sa.column("attended", sa.Boolean),
        sa.column("score", sa.Float),
        sa.column("passed", sa.Boolean),
        sa.column("notes", sa.Text),
        sa.column("recorded_at", sa.DateTime),
        sa.column("recorded_by_id", sa.Integer),
    )

    new_table = sa.table(
        "test_results_new",
        sa.column("id", sa.Integer),
        sa.column("test_registration_id", sa.Integer),
        sa.column("attended", sa.Boolean),
        sa.column("points", sa.Integer),
        sa.column("passed", sa.Boolean),
        sa.column("notes", sa.Text),
        sa.column("recorded_at", sa.DateTime),
        sa.column("recorded_by_id", sa.Integer),
    )

    all_rows = conn.execute(sa.select(old_table)).fetchall()
    for row in all_rows:
        score_value = row[3]
        points_value = int(round(score_value)) if score_value is not None else None
        conn.execute(
            sa.insert(new_table).values(
                id=row[0],
                test_registration_id=row[1],
                attended=row[2],
                points=points_value,
                passed=row[4],
                notes=row[5],
                recorded_at=row[6],
                recorded_by_id=row[7],
            )
        )

    op.drop_table("test_results")
    op.rename_table("test_results_new", "test_results")
