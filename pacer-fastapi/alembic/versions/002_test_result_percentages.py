"""Store test-result scores as percentages.

Revision ID: 002
Revises: 001
Create Date: 2026-08-05 00:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# These are the documented historical point scales.  This migration is the only
# place they are used: all subsequently entered values are already percentages.
_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            """
            SELECT results.id, results.points, tests.running_number
            FROM test_results AS results
            JOIN test_registrations AS registrations
              ON registrations.id = results.test_registration_id
            JOIN tests ON tests.id = registrations.test_id
            WHERE results.points IS NOT NULL
            """
        )
    ).mappings()

    for row in rows:
        divisor = _DIVISORS.get(row["running_number"])
        if divisor is None:
            print(
                f"WARNING: test result {row['id']} was not converted: "
                f"test number {row['running_number']} has no known point scale."
            )
            continue

        percentage = float(row["points"]) / divisor * 100
        connection.execute(
            sa.text("UPDATE test_results SET points = :percentage WHERE id = :id"),
            {"percentage": percentage, "id": row["id"]},
        )
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: test result {row['id']} converted to {percentage}, "
                "which is outside 0-100; review this result manually."
            )

    # SQLite needs a table rebuild to change the column affinity.  Batch mode
    # also makes this work on the project's other supported Alembic dialects.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="percentage",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
        )


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage",
            new_column_name="points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=True,
        )
