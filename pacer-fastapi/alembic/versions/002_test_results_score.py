"""test results score migration

Revision ID: 002
Revises: 001
Create Date: 2026-08-04 10:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add new score column as Float (nullable to allow migration)
    op.add_column("test_results", sa.Column("score", sa.Float(), nullable=True))

    conn = op.get_bind()

    # Migration SQL for SQLite: Use subquery to look up running_number and apply correct divisor
    # Tests 1,2,4,5 use divisor 60; Test 3,6 use divisor 30
    migration_sql = """
        UPDATE test_results
        SET score = CAST(points AS FLOAT) / CASE
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 1 THEN 60.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 2 THEN 60.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 3 THEN 30.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 4 THEN 60.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 5 THEN 60.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 6 THEN 30.0
        END * 100.0
        WHERE points IS NOT NULL
    """

    conn.execute(sa.text(migration_sql))

    # Check for any results that had running_number outside 1-6 (where score would be NULL due to CASE ELSE)
    check_sql = """
        SELECT COUNT(*) as cnt, t.running_number
        FROM test_results tr
        JOIN test_registrations trg ON tr.test_registration_id = trg.id
        JOIN tests t ON trg.test_id = t.id
        WHERE tr.points IS NOT NULL AND tr.score IS NULL AND t.running_number NOT IN (1, 2, 3, 4, 5, 6)
    """
    skipped_results = conn.execute(sa.text(check_sql)).fetchall()

    for row in skipped_results:
        count = row[0] if hasattr(row, '__getitem__') else row.cnt
        running_num = row[1] if len(row) > 1 else None
        if count and running_num:
            print(f"WARNING: {count} test result(s) with test number {running_num} not migrated (no known scale)")

    # Drop the old points column after successful migration
    op.drop_column("test_results", "points")


def downgrade() -> None:
    # Re-add points column with nullable=True for SQLite compatibility
    op.add_column("test_results", sa.Column("points", sa.Integer(), nullable=True))

    conn = op.get_bind()

    # Convert scores back to points using the reverse formula: points = score * divisor / 100
    migration_sql = """
        UPDATE test_results
        SET points = CAST(score * CASE
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 1 THEN 60.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 2 THEN 60.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 3 THEN 30.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 4 THEN 60.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 5 THEN 60.0
            WHEN (SELECT t.running_number FROM tests t
                  JOIN test_registrations trg ON t.id = trg.test_id
                  WHERE trg.id = test_registration_id) = 6 THEN 30.0
        END / 100.0 AS INTEGER)
        WHERE score IS NOT NULL
    """

    conn.execute(sa.text(migration_sql))

    # Drop the score column
    op.drop_column("test_results", "score")