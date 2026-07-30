"""convert points to score_percentage

Revision ID: 45848f3e8f03
Revises: 001
Create Date: 2026-07-30 07:16:15.794882

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '45848f3e8f03'
down_revision: Union[str, None] = '001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add the new column
    op.add_column('test_results', sa.Column('score_percentage', sa.Float(), nullable=True))

    connection = op.get_bind()

    # Use a more direct SQL approach for the data conversion to avoid Python loop overhead and potential issues
    # We handle tests 1,2,4,5 with divisor 60 and tests 3,6 with divisor 30
    op.execute(
        sa.text("""
            UPDATE test_results
            SET score_percentage = (
                SELECT (test_results.points * 100.0 / CASE
                    WHEN t.running_number IN (1, 2, 4, 5) THEN 60.0
                    WHEN t.running_number IN (3, 6) THEN 30.0
                    ELSE NULL END)
                FROM test_registrations reg
                JOIN tests t ON reg.test_id = t.id
                WHERE reg.id = test_results.test_registration_id
            )
            WHERE EXISTS (
                SELECT 1 FROM test_registrations reg
                JOIN tests t ON reg.test_id = t.id
                WHERE reg.id = test_results.test_registration_id
                AND t.running_number IN (1, 2, 3, 4, 5, 6)
            )
        """)
    )

    # Surface warnings for unconverted or out-of-range values as requested
    warnings = connection.execute(
        sa.text("""
            SELECT tr.id, tr.points, t.running_number, tr.score_percentage
            FROM test_results tr
            JOIN test_registrations reg ON tr.test_registration_id = reg.id
            JOIN tests t ON reg.test_id = t.id
            WHERE tr.points IS NOT NULL AND (
                t.running_number NOT IN (1, 2, 3, 4, 5, 6) OR
                tr.score_percentage < 0 OR
                tr.score_percentage > 100
            )
        """)
    ).all()

    for row in warnings:
        res_id, points, running_number, score = row
        if running_number not in (1, 2, 3, 4, 5, 6):
            print(f"WARNING: Test result {res_id} has unknown scale (Test #{running_number}). Skipping conversion.")
        elif score < 0 or score > 100:
            print(f"WARNING: Test result {res_id} converts to value outside [0, 100]: {score}%")

    # 3. Remove the old column
    op.drop_column('test_results', 'points')


def downgrade() -> None:
    # To downgrade, we add points back and try to recover from score_percentage
    # Note: This is lossy if original points were not integers or had precision issues,
    # but the model says points was Integer.
    op.add_column('test_results', sa.Column('points', sa.INTEGER(), nullable=True))

    connection = op.get_bind()
    results = connection.execute(
        sa.text("SELECT tr.id, tr.score_percentage, t.running_number "
                "FROM test_results tr "
                "JOIN test_registrations reg ON tr.test_registration_id = reg.id "
                "JOIN tests t ON reg.test_id = t.id")
    ).all()

    for row in results:
        res_id, percentage, running_number = row
        if percentage is None:
            continue

        divisor = None
        if running_number in (1, 2, 4, 5):
            divisor = 60.0
        elif running_number in (3, 6):
            divisor = 30.0

        if divisor:
            points = round((percentage / 100.0) * divisor)
            connection.execute(
                sa.text("UPDATE test_results SET points = :p WHERE id = :id"),
                {"p": points, "id": res_id}
            )

    op.drop_column('test_results', 'score_percentage')
