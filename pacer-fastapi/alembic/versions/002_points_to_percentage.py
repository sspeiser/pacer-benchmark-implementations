"""Convert test result points to percentage

Every existing result's points value is converted to a percentage using the
historical scale for its test's position in the course (tests 1, 2, 4, 5 were
out of 60 points; tests 3 and 6 out of 30).  Results whose test number has no
known scale are left unconverted and reported for manual review, as are
values that fall outside 0-100 after the formula is applied (stored as-is,
never clamped).

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# Test position in the course -> historical scale (points).
KNOWN_SCALES: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT r.id, r.points, t.running_number "
            "FROM test_results r "
            "JOIN test_registrations tr ON tr.id = r.test_registration_id "
            "JOIN tests t ON t.id = tr.test_id"
        )
    ).all()

    for result_id, points, running_number in rows:
        if points is None:
            continue
        if running_number not in KNOWN_SCALES:
            print(
                f"WARNING: test result {result_id} is on test number "
                f"{running_number}, which has no known scale; value {points} "
                "left unconverted — review by hand.",
                flush=True,
            )
            continue
        percentage = float(points) / KNOWN_SCALES[running_number] * 100.0
        if percentage < 0.0 or percentage > 100.0:
            # Data-quality problem: do NOT clamp. Store what the formula
            # produces and surface it for manual review.
            print(
                f"WARNING: test result {result_id} (test number {running_number}): "
                f"points {points} -> {percentage} is outside 0-100; stored "
                "as-is, not clamped — review by hand.",
                flush=True,
            )
        conn.execute(
            sa.text("UPDATE test_results SET points = :value WHERE id = :id"),
            {"value": percentage, "id": result_id},
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points", new_type=sa.Float(), new_column_name="percentage"
        )


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage", new_type=sa.Integer(), new_column_name="points"
        )
