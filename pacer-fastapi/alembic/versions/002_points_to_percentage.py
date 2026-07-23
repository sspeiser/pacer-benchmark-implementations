"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-07-23 00:00:00.000000

Historically a test result stored a bare integer ("points") whose scale was
implicit in the test's sequence number (tests 1, 2, 4, 5 were out of 60; tests
3 and 6 out of 30). This migration replaces that column with a 0-100 percentage
and converts every existing row using the per-test-number scale.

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


# Divisor for each test's running number (its position within the course).
SCALE_BY_TEST_NUMBER: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _has_column(bind: sa.engine.Connection, table: str, column: str) -> bool:
    inspector = sa.inspect(bind)
    return column in {col["name"] for col in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()

    # Idempotency: if the percentage column already exists, there is nothing to do.
    if _has_column(bind, "test_results", "percentage"):
        return

    op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

    # Convert existing points into a percentage using each test's scale. The
    # scale is reached via result -> registration -> test.running_number.
    rows = bind.execute(
        sa.text(
            """
            SELECT tr.id AS result_id, tr.points AS points, t.running_number AS running_number
            FROM test_results tr
            JOIN test_registrations reg ON tr.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            """
        )
    ).fetchall()

    unmapped: list[str] = []
    out_of_range: list[str] = []

    for row in rows:
        if row.points is None:
            # Ungraded result stays ungraded.
            continue

        divisor = SCALE_BY_TEST_NUMBER.get(row.running_number)
        if divisor is None:
            # No known scale for this test number: leave it unconverted rather
            # than guessing. Preserve the original value and surface it.
            bind.execute(
                sa.text("UPDATE test_results SET percentage = :value WHERE id = :id"),
                {"value": float(row.points), "id": row.result_id},
            )
            unmapped.append(
                f"  test_results.id={row.result_id}: test number "
                f"{row.running_number} has no known scale; left points value "
                f"{row.points} unconverted."
            )
            continue

        percentage = row.points * 100.0 / divisor
        # Do NOT clamp: a value outside 0-100 is a genuine data-quality problem
        # and must be surfaced, not hidden.
        bind.execute(
            sa.text("UPDATE test_results SET percentage = :value WHERE id = :id"),
            {"value": percentage, "id": row.result_id},
        )
        if percentage < 0 or percentage > 100:
            out_of_range.append(
                f"  test_results.id={row.result_id}: {row.points} points on test "
                f"number {row.running_number} (scale {divisor}) converts to "
                f"{percentage}%, which is outside 0-100."
            )

    if unmapped:
        print("WARNING: test results with no known scale (left unconverted):")
        for line in unmapped:
            print(line)
    if out_of_range:
        print("WARNING: test results converting to a value outside 0-100 (not clamped):")
        for line in out_of_range:
            print(line)

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("points")


def downgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind, "test_results", "points"):
        return

    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("percentage")
