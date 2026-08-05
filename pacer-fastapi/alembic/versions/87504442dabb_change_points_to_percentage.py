"""change points to percentage

Revision ID: 87504442dabb
Revises: 001
Create Date: 2026-08-05 18:36:15.946322

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '87504442dabb'
down_revision: Union[str, None] = '001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add the new column first
    op.add_column('test_results', sa.Column('percentage', sa.Float(), nullable=True))

    # Data migration
    connection = op.get_bind()
    
    # Convert points to percentage for test numbers 1-6
    # We use a subquery approach to be compatible with most SQLite versions
    # Note: SQLite does not support UPDATE ... FROM in very old versions, but we can use a correlated subquery.
    connection.execute(sa.text("""
        UPDATE test_results
        SET percentage = (
            SELECT CASE
                WHEN t.running_number IN (1, 2, 4, 5) THEN (test_results.points * 100.0 / 60.0)
                WHEN t.running_number IN (3, 6) THEN (test_results.points * 100.0 / 30.0)
                ELSE test_results.points
            END
            FROM test_registrations tr
            JOIN tests t ON tr.test_id = t.id
            WHERE tr.id = test_results.test_registration_id
        )
        WHERE points IS NOT NULL
    """))

    # Surface warnings for unconverted or out-of-range values
    print("Checking for data quality issues in test results migration...")
    results = connection.execute(sa.text("""
        SELECT tr.id, u.full_name, t.title, t.running_number, test_results.points, test_results.percentage
        FROM test_results
        JOIN test_registrations tr ON test_results.test_registration_id = tr.id
        JOIN users u ON tr.user_id = u.id
        JOIN tests t ON tr.test_id = t.id
        WHERE test_results.points IS NOT NULL AND (
            t.running_number NOT IN (1, 2, 3, 4, 5, 6) OR 
            test_results.percentage < 0 OR 
            test_results.percentage > 100
        )
    """)).fetchall()

    for row in results:
        print(f"WARNING: Result {row[0]} ({row[1]} - {row[2]}) has problematic score. "
              f"Test #{row[3]}, Points: {row[4]}, Percentage: {row[5]}")

    # Now remove the old column
    op.drop_column('test_results', 'points')



def downgrade() -> None:
    op.add_column('test_results', sa.Column('points', sa.INTEGER(), nullable=True))
    connection = op.get_bind()
    connection.execute(sa.text("""
        UPDATE test_results
        SET points = (
            SELECT CASE
                WHEN t.running_number IN (1, 2, 4, 5) THEN CAST((test_results.percentage * 60.0 / 100.0) AS INTEGER)
                WHEN t.running_number IN (3, 6) THEN CAST((test_results.percentage * 30.0 / 100.0) AS INTEGER)
                ELSE CAST(test_results.percentage AS INTEGER)
            END
            FROM test_registrations tr
            JOIN tests t ON tr.test_id = t.id
            WHERE tr.id = test_results.test_registration_id
        )
        WHERE percentage IS NOT NULL
    """))
    op.drop_column('test_results', 'percentage')
