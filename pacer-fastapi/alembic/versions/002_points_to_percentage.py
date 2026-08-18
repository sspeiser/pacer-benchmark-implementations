"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-18 00:00:00.000000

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

# Historical scales: test number (running_number within a course) -> divisor.
# Tests 1, 2, 4, 5 were graded out of 60 points; tests 3 and 6 out of 30.
SCALES: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _column_names(table: str) -> set[str]:
    bind = op.get_bind()
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def _flagged_rows(bind: sa.engine.Connection) -> tuple[list[tuple], list[tuple]]:
    """Return (unmapped, out_of_range) result rows for review by hand."""
    # Rows come back as (id, test_registration_id, points, test_number[, percentage]).
    # Results whose test number has no known scale (outside 1-6, or missing link).
    unmapped = bind.execute(
        sa.text(
            """
            SELECT test_results.id, test_registration_id, points,
                   (SELECT running_number FROM tests
                    WHERE id = (SELECT test_id FROM test_registrations
                                WHERE id = test_results.test_registration_id)) AS test_number
            FROM test_results
            WHERE points IS NOT NULL
              AND (
                (SELECT test_id FROM test_registrations
                 WHERE id = test_results.test_registration_id) IS NULL
                OR NOT EXISTS (SELECT 1 FROM tests t
                               WHERE t.id = (SELECT test_id FROM test_registrations
                                             WHERE id = test_results.test_registration_id)
                                 AND t.running_number BETWEEN 1 AND 6)
              )
            """
        )
    ).fetchall()
    # Results whose converted value lands outside 0-100 (genuine data-quality issue).
    out_of_range = bind.execute(
        sa.text(
            """
            SELECT test_results.id, test_registration_id, points,
                   (SELECT running_number FROM tests
                    WHERE id = (SELECT test_id FROM test_registrations
                                WHERE id = test_results.test_registration_id)) AS test_number,
                   points * 100.0 /
                       CASE (SELECT running_number FROM tests
                             WHERE id = (SELECT test_id FROM test_registrations
                                         WHERE id = test_results.test_registration_id))
                             WHEN 3 THEN 30
                             WHEN 6 THEN 30
                             ELSE 60 END AS percentage
            FROM test_results
            WHERE points IS NOT NULL
              AND (SELECT running_number FROM tests
                   WHERE id = (SELECT test_id FROM test_registrations
                               WHERE id = test_results.test_registration_id))
                    BETWEEN 1 AND 6
            """
        )
    ).fetchall()
    out_of_range = [row for row in out_of_range if not (0.0 <= row[4] <= 100.0)]
    return unmapped, out_of_range


def upgrade() -> None:
    if "test_results" not in sa.inspect(op.get_bind()).get_table_names():
        return  # table not present yet (e.g. initial schema created elsewhere)
    if "points" not in _column_names("test_results"):
        return  # already converted

    bind = op.get_bind()
    unmapped, out_of_range = _flagged_rows(bind)
    if unmapped:
        for row in unmapped:
            print(
                f"WARNING: test_result {row[0]} (registration {row[1]}, "
                f"points={row[2]}, test_number={row[3]}) has no known scale "
                "and was left unconverted — review by hand."
            )
    if out_of_range:
        for row in out_of_range:
            print(
                f"WARNING: test_result {row[0]} (registration {row[1]}, "
                f"points={row[2]}, test_number={row[3]}) converts to "
                f"{row[4]}%, outside 0-100 — stored as-is, review by hand."
            )

    op.add_column("test_results", sa.Column("percentage", sa.Float(), nullable=True))

    # Convert historical points to percentages. Multiply first so the division
    # comes out exact for values like 24/30 -> 80.0.
    bind.execute(
        sa.text(
            """
            UPDATE test_results
            SET percentage = CASE (SELECT running_number FROM tests
                                   WHERE id = (SELECT test_id FROM test_registrations
                                               WHERE id = test_results.test_registration_id))
                                WHEN 3 THEN points * 100.0 / 30
                                WHEN 6 THEN points * 100.0 / 30
                                ELSE points * 100.0 / 60 END
            WHERE points IS NOT NULL
              AND (SELECT running_number FROM tests
                   WHERE id = (SELECT test_id FROM test_registrations
                               WHERE id = test_results.test_registration_id))
                    BETWEEN 1 AND 6
            """
        )
    )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("points")


def downgrade() -> None:
    if "points" in _column_names("test_results") or "percentage" not in _column_names("test_results"):
        return
    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE test_results
            SET points = CAST(percentage *
                CASE (SELECT running_number FROM tests
                      WHERE id = (SELECT test_id FROM test_registrations
                                  WHERE id = test_results.test_registration_id))
                     WHEN 3 THEN 30
                     WHEN 6 THEN 30
                     ELSE 60 END / 100.0 AS INTEGER)
            WHERE percentage IS NOT NULL
              AND (SELECT running_number FROM tests
                   WHERE id = (SELECT test_id FROM test_registrations
                               WHERE id = test_results.test_registration_id))
                    BETWEEN 1 AND 6
            """
        )
    )
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("percentage")
