"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-07-22 00:00:00.000000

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

# Historical grading scale, by the test's running number within its course.
SCALES: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    with op.batch_alter_table("test_results") as batch:
        batch.add_column(sa.Column("percentage", sa.Float(), nullable=True))

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            """
            SELECT tr.id, tr.points, t.running_number
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t ON t.id = reg.test_id
            WHERE tr.points IS NOT NULL
            """
        )
    ).fetchall()

    unscaled: list[tuple[int, int, int]] = []
    out_of_range: list[tuple[int, float]] = []

    for row_id, points, running_number in rows:
        scale = SCALES.get(running_number)
        if scale is None:
            # No known scale — leave the value unconverted for review by hand.
            unscaled.append((row_id, points, running_number))
            percentage = float(points)
        else:
            percentage = points / scale * 100
            if percentage < 0 or percentage > 100:
                out_of_range.append((row_id, percentage))
        conn.execute(
            sa.text("UPDATE test_results SET percentage = :pct WHERE id = :id"),
            {"pct": percentage, "id": row_id},
        )

    for row_id, points, running_number in unscaled:
        print(
            f"WARNING: test_results.id={row_id} belongs to test number {running_number}, "
            f"which has no known scale. Its value ({points}) was left unconverted and "
            f"needs review by hand."
        )
    for row_id, percentage in out_of_range:
        print(
            f"WARNING: test_results.id={row_id} converts to {percentage}%, outside 0-100. "
            f"The value was stored as computed and needs review by hand."
        )

    with op.batch_alter_table("test_results") as batch:
        batch.drop_column("points")


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch:
        batch.add_column(sa.Column("points", sa.Integer(), nullable=True))
        batch.drop_column("percentage")
