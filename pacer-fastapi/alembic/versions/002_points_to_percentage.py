"""Convert test result points to percentages

Revision ID: 002
Revises: 001
Create Date: 2026-08-01 00:00:00.000000

Test scores were previously stored as raw points on a per-test scale that was
tribal knowledge (tests 1, 2, 4, 5 out of 60; tests 3 and 6 out of 30). This
migration converts every existing score to a 0-100 percentage and renames the
column so the new semantics are reflected everywhere it is stored.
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

# Historical per-test scale, keyed by the test's position within its course.
# Tests outside this table have no known scale and are left unconverted.
TEST_SCALES: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _warn(message: str) -> None:
    print(f"WARNING: {message}")


def upgrade() -> None:
    op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            """
            SELECT r.id, r.points, t.running_number
            FROM test_results r
            JOIN test_registrations reg ON r.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            WHERE r.points IS NOT NULL
            """
        )
    ).fetchall()

    for result_id, points, test_number in rows:
        divisor = TEST_SCALES.get(test_number)
        if divisor is None:
            _warn(
                f"test result {result_id} is on test #{test_number}, which has no "
                f"known scale; leaving its score ({points} pts) unconverted for manual review"
            )
            continue
        percentage = points / divisor * 100
        if percentage < 0 or percentage > 100:
            _warn(
                f"test result {result_id} converts to {percentage}% from {points} pts "
                f"(test #{test_number}, out of {divisor}); storing as-is — it was never "
                f"on the scale it claims — for manual review"
            )
        bind.execute(
            sa.text("UPDATE test_results SET percentage = :pct WHERE id = :id"),
            {"pct": percentage, "id": result_id},
        )

    op.drop_column("test_results", "points")


def downgrade() -> None:
    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            """
            SELECT r.id, r.percentage, t.running_number
            FROM test_results r
            JOIN test_registrations reg ON r.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            WHERE r.percentage IS NOT NULL
            """
        )
    ).fetchall()

    for result_id, percentage, test_number in rows:
        divisor = TEST_SCALES.get(test_number)
        if divisor is None:
            continue
        points = round(percentage / 100 * divisor)
        bind.execute(
            sa.text("UPDATE test_results SET points = :pts WHERE id = :id"),
            {"pts": points, "id": result_id},
        )

    op.drop_column("test_results", "percentage")
