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

# Historical points scale per test running_number (tribal knowledge, now retired).
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("test_results")}

    if "score_percent" not in columns:
        op.add_column("test_results", sa.Column("score_percent", sa.Float(), nullable=True))

    if "points" in columns:
        rows = bind.execute(
            sa.text(
                """
                SELECT res.id AS result_id,
                       res.points AS points,
                       t.running_number AS running_number
                FROM test_results res
                JOIN test_registrations reg ON reg.id = res.test_registration_id
                LEFT JOIN tests t ON t.id = reg.test_id
                """
            )
        ).fetchall()

        for row in rows:
            if row.points is None:
                continue  # ungraded stays ungraded

            divisor = DIVISORS.get(row.running_number)
            if divisor is None:
                # No known scale — keep the raw value for review by hand.
                value = float(row.points)
                print(
                    f"WARNING: test result id={row.result_id} belongs to test number "
                    f"{row.running_number}, which has no known points scale; "
                    f"value {row.points} stored UNCONVERTED — review by hand."
                )
            else:
                value = row.points / divisor * 100
                if value < 0 or value > 100:
                    print(
                        f"WARNING: test result id={row.result_id} converts to {value}% "
                        f"(points={row.points}, divisor={divisor}), outside 0-100; "
                        f"stored as-is — review by hand."
                    )

            bind.execute(
                sa.text("UPDATE test_results SET score_percent = :value WHERE id = :id"),
                {"value": value, "id": row.result_id},
            )

        with op.batch_alter_table("test_results") as batch_op:
            batch_op.drop_column("points")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("test_results")}

    if "points" not in columns:
        op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    if "score_percent" in columns:
        rows = bind.execute(
            sa.text(
                """
                SELECT res.id AS result_id,
                       res.score_percent AS score_percent,
                       t.running_number AS running_number
                FROM test_results res
                JOIN test_registrations reg ON reg.id = res.test_registration_id
                LEFT JOIN tests t ON t.id = reg.test_id
                """
            )
        ).fetchall()

        for row in rows:
            if row.score_percent is None:
                continue
            divisor = DIVISORS.get(row.running_number)
            if divisor is None:
                value = round(row.score_percent)
            else:
                value = round(row.score_percent * divisor / 100)
            bind.execute(
                sa.text("UPDATE test_results SET points = :value WHERE id = :id"),
                {"value": value, "id": row.result_id},
            )

        with op.batch_alter_table("test_results") as batch_op:
            batch_op.drop_column("score_percent")
