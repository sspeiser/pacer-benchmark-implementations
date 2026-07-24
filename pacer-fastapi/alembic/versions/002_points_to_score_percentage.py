"""Convert test_results.points to a 0-100 percentage score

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

# Historical scale each test number was graded out of, before scores were
# stored as percentages.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="score",
            existing_type=sa.Integer(),
            type_=sa.Float(),
        )

    bind = op.get_bind()

    rows = bind.execute(
        sa.text(
            """
            SELECT tr.id, tr.score, t.running_number
            FROM test_results tr
            JOIN test_registrations treg ON treg.id = tr.test_registration_id
            JOIN tests t ON t.id = treg.test_id
            WHERE tr.score IS NOT NULL
            """
        )
    ).fetchall()

    unmapped = []
    out_of_range = []

    for result_id, score, running_number in rows:
        divisor = DIVISORS.get(running_number)
        if divisor is None:
            unmapped.append((result_id, running_number, score))
            continue

        new_score = score / divisor * 100
        bind.execute(
            sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
            {"score": new_score, "id": result_id},
        )
        if new_score < 0 or new_score > 100:
            out_of_range.append((result_id, running_number, score, new_score))

    if unmapped:
        print("WARNING: test_results rows with a test running_number outside 1-6 "
              "have no known scale and were left unconverted (still raw points):")
        for result_id, running_number, score in unmapped:
            print(f"  test_result id={result_id} running_number={running_number} points={score}")

    if out_of_range:
        print("WARNING: test_results rows converted to a percentage outside 0-100 "
              "(the original score was never on the scale it claims):")
        for result_id, running_number, score, new_score in out_of_range:
            print(
                f"  test_result id={result_id} running_number={running_number} "
                f"points={score} -> score={new_score}"
            )


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "score",
            new_column_name="points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
        )
