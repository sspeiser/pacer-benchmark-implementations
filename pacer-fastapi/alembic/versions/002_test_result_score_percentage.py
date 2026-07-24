"""Convert test result points to a 0-100 percentage score

Revision ID: 002
Revises: 001
Create Date: 2026-07-24 00:00:00.000000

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

# Historical points-to-percentage scale, keyed by test running_number.
# Tests outside this range have no known scale and are left unconverted.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    conn = op.get_bind()

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.add_column(sa.Column("score", sa.Float(), nullable=True))

    # Default: copy points across unconverted (covers rows whose test's
    # running_number falls outside the known scale table).
    conn.execute(sa.text("UPDATE test_results SET score = points WHERE points IS NOT NULL"))

    for running_number, divisor in DIVISORS.items():
        conn.execute(
            sa.text(
                """
                UPDATE test_results
                SET score = points * 100.0 / :divisor
                WHERE points IS NOT NULL
                  AND test_registration_id IN (
                      SELECT tr.id FROM test_registrations tr
                      JOIN tests t ON tr.test_id = t.id
                      WHERE t.running_number = :running_number
                  )
                """
            ),
            {"divisor": divisor, "running_number": running_number},
        )

    unmapped = conn.execute(
        sa.text(
            """
            SELECT res.id, t.running_number
            FROM test_results res
            JOIN test_registrations tr ON res.test_registration_id = tr.id
            JOIN tests t ON tr.test_id = t.id
            WHERE res.points IS NOT NULL
              AND t.running_number NOT IN (1, 2, 3, 4, 5, 6)
            """
        )
    ).fetchall()
    if unmapped:
        details = ", ".join(f"result#{row[0]} (test running_number={row[1]})" for row in unmapped)
        print(
            "WARNING: test_results migration left the following rows unconverted "
            f"because their test has no known 1-6 scale: {details}. Review by hand."
        )

    out_of_range = conn.execute(
        sa.text(
            "SELECT id, score FROM test_results WHERE score IS NOT NULL AND (score < 0 OR score > 100)"
        )
    ).fetchall()
    if out_of_range:
        details = ", ".join(f"result#{row[0]}={row[1]}" for row in out_of_range)
        print(
            "WARNING: test_results migration produced out-of-range percentages "
            f"(not clamped, left as-is for review): {details}."
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("points")


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.add_column(sa.Column("points", sa.Integer(), nullable=True))

    op.get_bind().execute(sa.text("UPDATE test_results SET points = CAST(score AS INTEGER) WHERE score IS NOT NULL"))

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("score")
