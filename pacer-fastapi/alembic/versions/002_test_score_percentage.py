"""convert test scores from points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-04 10:15:00.000000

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

# Test number to divisor mapping (based on running_number)
TEST_DIVISOR = {
    1: 60.0,
    2: 60.0,
    3: 30.0,
    4: 60.0,
    5: 60.0,
    6: 30.0,
}


def upgrade() -> None:
    conn = op.get_bind()
    
    # Add new score column as Float (nullable) - use batch mode for SQLite compatibility
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.add_column(sa.Column("score", sa.Float(), nullable=True))
    
    # Get all test results with their points and associated test's running_number
    result = conn.execute(sa.text("""
        SELECT tr.id, tr.points, t.running_number
        FROM test_results tr
        JOIN test_registrations reg ON tr.test_registration_id = reg.id
        JOIN tests t ON reg.test_id = t.id
        WHERE tr.points IS NOT NULL
    """))
    
    updated_count = 0
    warned_rows = []
    
    for row in result:
        score_id, points, test_num = row
        
        # Determine divisor based on test number (running_number)
        if test_num not in TEST_DIVISOR:
            # Unknown test number - cannot determine scale, leave unconverted and warn
            warned_rows.append((score_id, points, test_num))
            continue
        
        divisor = TEST_DIVISOR[test_num]
        
        # Calculate percentage
        if points is not None:
            new_score = (points / divisor) * 100.0
            conn.execute(
                sa.text("UPDATE test_results SET score = :score WHERE id = :id"),
                {"score": new_score, "id": score_id}
            )
            updated_count += 1
    
    if warned_rows:
        print(f"WARNING: {len(warned_rows)} rows have unknown test numbers (not in 1-6):")
        for row in warned_rows[:20]:
            print(f"  ID={row[0]}, points={row[1]}, test_num={row[2]}")
    
    # Drop the old points column - use batch mode for SQLite compatibility
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("points")
    
    print(f"Migrated {updated_count} test results from points to percentage")


def downgrade() -> None:
    conn = op.get_bind()
    
    # Add back the points column as Integer (nullable)
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.add_column(sa.Column("points", sa.Integer(), nullable=True))
    
    result = conn.execute(sa.text("""
        SELECT tr.id, t.running_number FROM test_results tr
        JOIN test_registrations reg ON tr.test_registration_id = reg.id
        JOIN tests t ON reg.test_id = t.id
        WHERE tr.score IS NOT NULL
    """))
    
    for row in result:
        score_id, test_num = row
        
        # Get the current score value
        score_row = conn.execute(
            sa.text("SELECT score FROM test_results WHERE id = :id"),
            {"id": score_id}
        ).first()
        
        if not score_row or score_row[0] is None:
            continue
            
        score = score_row[0]
            
        # Determine divisor based on test number (running_number)
        if test_num not in TEST_DIVISOR:
            continue
        
        divisor = TEST_DIVISOR[test_num]
        
        # Convert percentage back to points
        new_points = int(round((score / 100.0) * divisor))
        conn.execute(
            sa.text("UPDATE test_results SET points = :points WHERE id = :id"),
            {"points": new_points, "id": score_id}
        )
    
    # Drop the score column
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.drop_column("score")
