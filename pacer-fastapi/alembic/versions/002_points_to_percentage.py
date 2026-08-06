"""Convert test result points to percentage score

Revision ID: 002
Revises: 001
Create Date: 2026-08-06 00:00:00.000000

Test results used to store a raw "points" value whose scale depended on the
test's running number (tests 1, 2, 4, 5 were out of 60; tests 3, 6 were out
of 30). This migration replaces that column with a "score" column expressed
as a 0-100 percentage.

For existing rows, the conversion is:

    score = points / divisor_for_running_number * 100

Rows whose test has a running number outside 1-6 have no known divisor, so
they are copied across unconverted (the raw points value is preserved as-is
in the new column) and a warning is printed naming the row. Likewise, if a
conversion produces a value outside 0-100, the value is stored as computed
(not clamped) and a warning is printed, since that indicates the original
data was never on the scale it claimed.

This migration is idempotent: it only performs the data conversion if the
old "points" column is still present.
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


# Historical points-scale divisor per test running number.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {c["name"] for c in inspector.get_columns("test_results")}

    if "score" not in existing_columns:
        with op.batch_alter_table("test_results") as batch_op:
            batch_op.add_column(sa.Column("score", sa.Float(), nullable=True))

    if "points" in existing_columns:
        rows = bind.execute(
            sa.text(
                """
                SELECT tr.id, tr.points, t.running_number
                FROM test_results tr
                JOIN test_registrations treg ON treg.id = tr.test_registration_id
                JOIN tests t ON t.id = treg.test_id
                WHERE tr.points IS NOT NULL
                """
            )
        ).fetchall()

        warnings: list[str] = []
        for result_id, points, running_number in rows:
            divisor = DIVISORS.get(running_number)
            if divisor is None:
                score = points
                warnings.append(
                    f"test_result id={result_id}: test running_number={running_number} "
                    f"has no known points scale; left unconverted (points={points})."
                )
            else:
                score = points / divisor * 100
                if score < 0 or score > 100:
                    warnings.append(
                        f"test_result id={result_id}: converted score {score} is outside "
                        f"0-100 (points={points}, running_number={running_number}, "
                        f"divisor={divisor}). Stored as-is for review."
                    )
            bind.execute(
                sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
                {"score": score, "id": result_id},
            )

        for warning in warnings:
            print(f"WARNING: {warning}")

        with op.batch_alter_table("test_results") as batch_op:
            batch_op.drop_column("points")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {c["name"] for c in inspector.get_columns("test_results")}

    if "points" not in existing_columns:
        with op.batch_alter_table("test_results") as batch_op:
            batch_op.add_column(sa.Column("points", sa.Integer(), nullable=True))

    if "score" in existing_columns:
        with op.batch_alter_table("test_results") as batch_op:
            batch_op.drop_column("score")
