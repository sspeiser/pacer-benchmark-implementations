"""Add course run overview per-instructor navigation

Revision ID: 004
Revises: 003
Create Date: 2026-08-06

This spec adds instructor-scoped navigation, per-run overviews,
and per-run enrollment pages. No schema changes are required.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
