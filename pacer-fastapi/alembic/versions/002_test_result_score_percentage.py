"""Convert test result points to a 0-100 percentage score

Revision ID: 002
Revises: 001
Create Date: 2026-07-24 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, text

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Historical points-per-test scale, keyed by the test's running_number (1-indexed
# position within its course). Tests outside this map have no known scale.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "score" not in columns:
        op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))

    if "points" in columns:
        rows = bind.execute(
            text(
                """
                SELECT tr.id AS result_id, tr.points AS points, t.running_number AS running_number
                FROM test_results tr
                JOIN test_registrations treg ON tr.test_registration_id = treg.id
                JOIN tests t ON treg.test_id = t.id
                WHERE tr.points IS NOT NULL
                """
            )
        ).fetchall()

        warnings: list[str] = []
        for row in rows:
            divisor = DIVISORS.get(row.running_number)
            if divisor is None:
                score = float(row.points)
                warnings.append(
                    f"test_results.id={row.result_id}: test number {row.running_number} has no "
                    f"known scale; points ({row.points}) left unconverted as {score}"
                )
            else:
                score = row.points / divisor * 100
                if not (0 <= score <= 100):
                    warnings.append(
                        f"test_results.id={row.result_id}: converted score {score} is outside "
                        f"0-100 (points={row.points}, test number={row.running_number}, "
                        f"divisor={divisor})"
                    )

            bind.execute(
                text("UPDATE test_results SET score = :score WHERE id = :id"),
                {"score": score, "id": row.result_id},
            )

        for warning in warnings:
            print(f"WARNING: {warning}")

        with op.batch_alter_table("test_results") as batch_op:
            batch_op.drop_column("points")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "points" not in columns:
        op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    if "score" in columns:
        with op.batch_alter_table("test_results") as batch_op:
            batch_op.drop_column("score")
