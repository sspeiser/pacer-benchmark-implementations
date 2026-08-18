"""Convert test result points to percentages

Historical test scales (tribal knowledge): tests 1, 2, 4 and 5 were graded
out of 60 points; tests 3 and 6 out of 30. This migration converts every
existing result's points value to a percentage (0-100) and replaces the
``points`` column with a ``percentage`` column.

Revision ID: 002
Revises: 001
Create Date: 2026-08-18 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect as sa_inspect  # noqa: F401

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    columns = {col["name"] for col in sa_inspect(conn).get_columns("test_results")}

    # Idempotency: if the points column is gone the conversion already ran.
    if "points" not in columns:
        print("002_points_to_percentage: nothing to do, points column already removed.")
        return

    op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

    # Convert per known scale. Test number = position of the test within its
    # course (tests.running_number); reached via result -> registration -> test.
    for divisor, numbers in ((60, (1, 2, 4, 5)), (30, (3, 6))):
        stmt = sa.text(
            "UPDATE test_results SET percentage = points * 100.0 / :divisor "
            "WHERE points IS NOT NULL AND test_registration_id IN ("
            "  SELECT tr.id FROM test_registrations tr "
            "  JOIN tests t ON t.id = tr.test_id "
            "  WHERE t.running_number IN :numbers"
            ")"
        ).bindparams(sa.bindparam("numbers", expanding=True))
        result = conn.execute(stmt, {"divisor": divisor, "numbers": list(numbers)})
        print(
            f"002_points_to_percentage: converted {result.rowcount} result(s) "
            f"divided by {divisor}."
        )

    # Rows whose test number has no known scale: left unconverted, flagged for
    # manual review.
    unmapped = conn.execute(
        sa.text(
            "SELECT tr.id, tr.test_registration_id, tr.points, t.running_number "
            "FROM test_results tr "
            "JOIN test_registrations reg ON reg.id = tr.test_registration_id "
            "JOIN tests t ON t.id = reg.test_id "
            "WHERE t.running_number NOT IN (1, 2, 3, 4, 5, 6) AND tr.points IS NOT NULL"
        )
    ).all()
    for row in unmapped:
        print(
            f"WARNING: test result id={row.id} (test_registration_id={row.test_registration_id}, "
            f"points={row.points}) belongs to test {row.running_number}, which has no known "
            "scale. Left unconverted — review by hand."
        )

    # Rows that convert outside 0-100: the score was never on the scale it
    # claims. Stored as-is (no clamping) and surfaced for manual review.
    out_of_range = conn.execute(
        sa.text(
            "SELECT tr.id, tr.percentage FROM test_results tr "
            "WHERE tr.percentage IS NOT NULL AND (tr.percentage < 0 OR tr.percentage > 100)"
        )
    ).all()
    for row in out_of_range:
        print(
            f"WARNING: test result id={row.id} converted to {row.percentage}, "
            "which is outside 0-100. Stored as-is — review by hand."
        )

    op.execute("ALTER TABLE test_results DROP COLUMN points")


def downgrade() -> None:
    # The original per-test scale information cannot be recovered reliably;
    # a downgrade is not supported.
    raise NotImplementedError("Downgrade of 002_points_to_percentage is not supported.")
