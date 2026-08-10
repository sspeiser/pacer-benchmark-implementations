"""Store test result scores as percentages.

Revision ID: 002
Revises: 001
Create Date: 2026-08-10 00:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    # Renaming first preserves every old value, including values for tests whose
    # scale is unknown. SQLite needs batch mode to change the declared type.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="percentage",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
        )

    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            """
            SELECT test_results.id, test_results.percentage, tests.running_number
            FROM test_results
            JOIN test_registrations
              ON test_registrations.id = test_results.test_registration_id
            JOIN tests ON tests.id = test_registrations.test_id
            WHERE test_results.percentage IS NOT NULL
            """
        )
    ).mappings()

    for row in rows:
        result_id = int(row["id"])
        test_number = int(row["running_number"])
        old_points = float(row["percentage"])
        divisor = _SCALES.get(test_number)
        if divisor is None:
            print(
                "WARNING: test result "
                f"{result_id} has unknown scale for test number {test_number}; "
                f"leaving value {old_points} unconverted"
            )
            continue

        percentage = old_points / divisor * 100
        connection.execute(
            sa.text("UPDATE test_results SET percentage = :value WHERE id = :id"),
            {"value": percentage, "id": result_id},
        )
        if not 0 <= percentage <= 100:
            print(f"WARNING: test result {result_id} converted to out-of-range percentage {percentage}")


def downgrade() -> None:
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            """
            SELECT test_results.id, test_results.percentage, tests.running_number
            FROM test_results
            JOIN test_registrations
              ON test_registrations.id = test_results.test_registration_id
            JOIN tests ON tests.id = test_registrations.test_id
            WHERE test_results.percentage IS NOT NULL
            """
        )
    ).mappings()
    for row in rows:
        divisor = _SCALES.get(int(row["running_number"]))
        if divisor is not None:
            points = float(row["percentage"]) * divisor / 100
            connection.execute(
                sa.text("UPDATE test_results SET percentage = :value WHERE id = :id"),
                {"value": points, "id": int(row["id"])},
            )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage",
            new_column_name="points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=True,
        )
