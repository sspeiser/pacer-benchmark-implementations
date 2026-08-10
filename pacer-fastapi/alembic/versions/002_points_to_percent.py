"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-10 00:00:00.000000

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

# Historical grading scales by test running number. Tests 1, 2, 4 and 5 were
# graded out of 60 points; tests 3 and 6 out of 30.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    conn = op.get_bind()
    columns = [c["name"] for c in sa.inspect(conn).get_columns("test_results")]
    if "score_percent" in columns:
        # Already converted (e.g. by a previous run) — nothing to do.
        return

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="score_percent",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
        )

    rows = conn.execute(
        sa.text(
            """
            SELECT tr.id, tr.score_percent, t.running_number
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t ON t.id = reg.test_id
            WHERE tr.score_percent IS NOT NULL
            """
        )
    ).fetchall()

    for result_id, points, running_number in rows:
        divisor = DIVISORS.get(running_number)
        if divisor is None:
            print(
                f"WARNING: test_results row id={result_id}: test number "
                f"{running_number} has no known scale; points value {points} "
                f"left unconverted — review by hand."
            )
            continue
        percent = points / divisor * 100
        if percent < 0 or percent > 100:
            print(
                f"WARNING: test_results row id={result_id}: {points} points on "
                f"test number {running_number} (scale {divisor}) converts to "
                f"{percent}%, outside 0-100 — stored as-is for review."
            )
        conn.execute(
            sa.text("UPDATE test_results SET score_percent = :p WHERE id = :id"),
            {"p": percent, "id": result_id},
        )


def downgrade() -> None:
    raise NotImplementedError("Points-to-percentage conversion is not reversible.")
