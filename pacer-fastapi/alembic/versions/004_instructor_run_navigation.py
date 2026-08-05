"""Instructor run navigation

This migration documents the schema state for spec 004.
No database changes are required - all needed fields already exist:
- CourseRun.title (exists since initial)
- CourseRun.instructor_id (added in 003)
- CourseRun.status (added in 003)

The course run overview, enrollments, schedule, and test dates pages
are new application-level features that don't require schema changes.

Revision ID: 004
Revises: 003
Create Date: 2026-08-05 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass  # No schema changes needed for this spec


def downgrade() -> None:
    pass