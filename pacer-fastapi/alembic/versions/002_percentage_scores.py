"""Convert historical test points to percentages.

Revision ID: 002
Revises: 001
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Keep the migration compatible with the existing (points) schema.  The
    # revision itself makes this operation idempotent: Alembic will not run it
    # again once 002 is recorded.
    op.alter_column("test_results", "points", new_column_name="percentage")
    bind = op.get_bind()

    rows = bind.execute(
        sa.text(
            """
            SELECT tr.id, tr.percentage, t.running_number
            FROM test_results AS tr
            JOIN test_registrations AS r ON r.id = tr.test_registration_id
            JOIN tests AS t ON t.id = r.test_id
            WHERE tr.percentage IS NOT NULL
            """
        )
    ).fetchall()
    divisors = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}
    for result_id, points, test_number in rows:
        divisor = divisors.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test result {result_id} has unknown test number "
                f"{test_number}; left unconverted"
            )
            continue
        percentage = points / divisor * 100
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: test result {result_id} converted to {percentage}, "
                "outside 0-100; stored without clamping"
            )
        bind.execute(
            sa.text("UPDATE test_results SET percentage = :percentage WHERE id = :id"),
            {"percentage": percentage, "id": result_id},
        )
    bind.commit()


def downgrade() -> None:
    # A reverse conversion cannot know whether a post-migration percentage was
    # historical points, so only restore the column name.
    op.alter_column("test_results", "percentage", new_column_name="points")
