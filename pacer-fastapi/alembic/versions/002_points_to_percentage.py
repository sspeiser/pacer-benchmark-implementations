"""Convert historical test points to percentages.

Revision ID: 002
Revises: 001
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()

    # Report data which cannot be safely converted before changing the column.
    unknown = connection.execute(sa.text(
        """SELECT tr.id, t.running_number
           FROM test_results tr
           JOIN test_registrations r ON r.id = tr.test_registration_id
           JOIN tests t ON t.id = r.test_id
           WHERE tr.points IS NOT NULL AND (t.running_number < 1 OR t.running_number > 6)"""
    )).fetchall()
    for result_id, number in unknown:
        print(f"WARNING: test result {result_id} has unknown test number {number}; left unconverted")

    invalid = connection.execute(sa.text(
        """SELECT tr.id, t.running_number, tr.points,
                  tr.points * 100.0 / CASE WHEN t.running_number IN (1,2,4,5) THEN 60 ELSE 30 END
           FROM test_results tr
           JOIN test_registrations r ON r.id = tr.test_registration_id
           JOIN tests t ON t.id = r.test_id
           WHERE tr.points IS NOT NULL AND t.running_number BETWEEN 1 AND 6
             AND (tr.points * 100.0 / CASE WHEN t.running_number IN (1,2,4,5) THEN 60 ELSE 30 END < 0
                  OR tr.points * 100.0 / CASE WHEN t.running_number IN (1,2,4,5) THEN 60 ELSE 30 END > 100)"""
    )).fetchall()
    for result_id, number, points, converted in invalid:
        print(
            f"WARNING: test result {result_id} (test {number}, value {points}) "
            f"converts to {converted}, outside 0-100"
        )

    connection.execute(sa.text(
        """UPDATE test_results
           SET points = points * 100.0 /
             CASE WHEN (SELECT running_number FROM tests t
                        JOIN test_registrations r ON r.test_id = t.id
                        WHERE r.id = test_results.test_registration_id) IN (1,2,4,5)
                  THEN 60 ELSE 30 END
           WHERE points IS NOT NULL
             AND (SELECT running_number FROM tests t
                  JOIN test_registrations r ON r.test_id = t.id
                  WHERE r.id = test_results.test_registration_id) BETWEEN 1 AND 6"""
    ))

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column("points", new_column_name="percentage", type_=sa.Float())


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column("percentage", new_column_name="points", type_=sa.Integer())
