"""Convert points to percentage (one-time historical migration)

Revision ID: 002
Revises: 001
Create Date: 2026-01-01 00:01:00.000000

Requirements:
- Every existing test result's points value is converted to a percentage by:
  dividing by the scale for its test's running_number, then multiplying by 100.
- Scale mapping: test 1,2,4,5 → divisor 60; test 3,6 → divisor 30
- Null scores stay null
- Scores for tests outside 1-6 are left unconverted with a warning
- Scores that produce values outside 0-100 are stored as-is (not clamped)
  and surfaced with a warning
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

# Scale (divisor) per test running_number
SCALE_BY_TEST_NUMBER: dict[int, float] = {
    1: 60.0,
    2: 60.0,
    3: 30.0,
    4: 60.0,
    5: 60.0,
    6: 30.0,
}


def upgrade() -> None:
    # On SQLite we need to do the type change manually (rename + recreate)
    conn = op.get_bind()

    # Step 1: Read all existing test results with their test running_number
    # We join test_results -> test_registrations -> tests to get running_number
    sql = """
        SELECT tr.id, tr.points, t.running_number
        FROM test_results tr
        JOIN test_registrations r ON r.id = tr.test_registration_id
        JOIN tests t ON t.id = r.test_id
    """
    rows = conn.execute(sa.text(sql)).fetchall()

    # Convert points to percentage where possible
    warnings: list[str] = []
    updates: list[tuple[int, float]] = []
    for row in rows:
        result_id = row[0]
        points = row[1]
        running_number = row[2]

        # Null scores stay null
        if points is None:
            continue

        # If test number outside 1-6, leave unconverted and warn
        if running_number not in SCALE_BY_TEST_NUMBER:
            warnings.append(
                f"Test result id={result_id}: test running_number {running_number} "
                "has no known scale — left unconverted."
            )
            continue

        divisor = SCALE_BY_TEST_NUMBER[running_number]
        percentage = (points / divisor) * 100.0

        # If value outside 0-100, store it but warn
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"Test result id={result_id}: converted value {percentage} is outside "
                "0-100 — stored as-is (not clamped) for manual review."
            )

        updates.append((result_id, percentage))

    # Apply conversions
    for result_id, pct in updates:
        conn.execute(
            sa.text("UPDATE test_results SET points = :pct WHERE id = :id"),
            {"pct": pct, "id": result_id},
        )

    # Print warnings (visible during migration)
    for w in warnings:
        print(f"WARNING: {w}")

    # Step 2: Rename the column from 'points' to 'percentage' and change type to Float
    # SQLite requires table recreation for type changes
    bind = op.get_bind()
    dialect_name = bind.dialect.name

    if dialect_name == "sqlite":
        # SQLite approach: recreate table with renamed/retyped column
        _recreate_test_results_operaions(op, conn)
    else:
        # For other DBs, try in-place rename + type change
        op.alter_column(
            "test_results", "points", new_column_name="percentage"
        )
        op.alter_column(
            "test_results",
            "percentage",
            type_=sa.Float(),
            existing_type=sa.Integer(),
            existing_nullable=True,
        )


def _recreate_test_results_operaions(op, conn) -> None:
    """Recreate test_results table with percentage Float column on SQLite."""
    # Create new table with the changed schema
    op.create_table(
        "test_results_new",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("test_registration_id", sa.Integer(), nullable=False),
        sa.Column("attended", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("percentage", sa.Float(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["recorded_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(
            ["test_registration_id"], ["test_registrations.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("test_registration_id"),
    )

    # Copy data: map old 'points' → new 'percentage'
    conn.execute(sa.text("""
        INSERT INTO test_results_new
            (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
        SELECT
            id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id
        FROM test_results
    """))

    # Drop old table and rename new one
    op.drop_table("test_results")
    op.rename_table("test_results_new", "test_results")


def downgrade() -> None:
    # Reverse the migration: rename back to points as Integer
    conn = op.get_bind()
    dialect_name = conn.dialect.name

    if dialect_name == "sqlite":
        op.create_table(
            "test_results_old",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("test_registration_id", sa.Integer(), nullable=False),
            sa.Column("attended", sa.Boolean(), nullable=False, server_default="0"),
            sa.Column("points", sa.Integer(), nullable=True),
            sa.Column("passed", sa.Boolean(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("recorded_at", sa.DateTime(), nullable=False),
            sa.Column("recorded_by_id", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["recorded_by_id"], ["users.id"]),
            sa.ForeignKeyConstraint(
                ["test_registration_id"], ["test_registrations.id"]
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("test_registration_id"),
        )

        conn.execute(sa.text("""
            INSERT INTO test_results_old
                (id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id)
            SELECT
                id, test_registration_id, attended, CAST(percentage AS INTEGER), passed, notes, recorded_at, recorded_by_id
            FROM test_results
        """))

        op.drop_table("test_results")
        op.rename_table("test_results_old", "test_results")
    else:
        op.alter_column(
            "test_results",
            "percentage",
            type_=sa.Integer(),
            existing_type=sa.Float(),
            existing_nullable=True,
        )
        op.alter_column(
            "test_results", "percentage", new_column_name="points"
        )
