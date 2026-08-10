"""Store test result scores as percentages.

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000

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
    """Rename points and convert all pre-existing scores exactly once."""
    connection = op.get_bind()
    columns = {column["name"] for column in sa.inspect(connection).get_columns("test_results")}

    # Alembic records this revision after a successful run, but these guards also
    # make the data operation safe if a partially applied migration is retried.
    if "points" not in columns:
        return
    if "percentage" not in columns:
        op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

    rows = connection.execute(
        sa.text(
            """
            SELECT test_results.id, test_results.points, tests.running_number
            FROM test_results
            JOIN test_registrations
              ON test_registrations.id = test_results.test_registration_id
            JOIN tests ON tests.id = test_registrations.test_id
            WHERE test_results.points IS NOT NULL
            """
        )
    ).fetchall()

    for result_id, points, test_number in rows:
        divisor = _SCALES.get(test_number)
        if divisor is None:
            percentage = float(points)
            print(
                "WARNING: test result "
                f"{result_id} belongs to unknown test number {test_number}; "
                f"leaving score {points} unconverted for manual review."
            )
        else:
            percentage = float(points) / divisor * 100
            if not 0 <= percentage <= 100:
                print(
                    "WARNING: test result "
                    f"{result_id} converted to out-of-range percentage {percentage}; "
                    "stored without clamping for manual review."
                )
        connection.execute(
            sa.text("UPDATE test_results SET percentage = :percentage WHERE id = :id"),
            {"percentage": percentage, "id": result_id},
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("points")


def downgrade() -> None:
    """Restore the old points column and its test-specific scales."""
    connection = op.get_bind()
    columns = {column["name"] for column in sa.inspect(connection).get_columns("test_results")}
    if "percentage" not in columns:
        return
    if "points" not in columns:
        op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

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
    ).fetchall()
    for result_id, percentage, test_number in rows:
        divisor = _SCALES.get(test_number)
        points = percentage if divisor is None else percentage * divisor / 100
        connection.execute(
            sa.text("UPDATE test_results SET points = :points WHERE id = :id"),
            {"points": points, "id": result_id},
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("percentage")
