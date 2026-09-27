"""Instructor-scoped navigation and the run's own overview

Assigns instructors to existing course runs so that instructor-specified
navigation works. Run 2 (Spring 2026, active) is assigned to user id 1
(instructor). Run 3 (Fall 2026, active) is also assigned to user id 1.

Revision ID: 004
Revises: 003
Create Date: 2026-08-01 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Assign instructor (user id 1) to active course runs so the navigation
    # spec has something to work with.
    conn = op.get_bind()
    conn.execute(
        sa.text("UPDATE course_runs SET instructor_id = 1 WHERE status = 'active'")
    )


def downgrade() -> None:
    pass
