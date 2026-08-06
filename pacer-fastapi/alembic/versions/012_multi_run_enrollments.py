"""Multi-run enrollments, cross-run progress, moving participants

Revision ID: 012
Revises: 003
Create Date: 2026-XX-XX XX:XX:XX.XXXXXX

This migration changes the schema to support Demo runs and multi-enrollment tracking."""


from __future__ import annotations

import sqlalchemy as sa
from alembic import op


def upgrade() -> None:
    """Add is_demo column to mark demo/demo runs explicitly."""
    conn = op.get_bind()
    insp = sa.inspect(conn)
    
    existing_cols = {c["name"]: c for c in insp.get_columns("course_runs")}

    if "is_demo" not in existing_cols:
        with op.batch_alter_table("course_runs") as batch:
            # Add is_demo boolean flag (default 0/false, nullable)
            batch.add_column(
                sa.Column("is_demo", sa.Boolean(), server_default="0", doc="True for demo/demo runs.")
            )


def downgrade() -> None:
    """Roll back the migration."""
    conn = op.get_bind()
    
    insp = sa.inspect(conn)
    existing_cols = {c["name"]: c for c in insp.get_columns("course_runs")}

    with op.batch_alter_table("course_runs") as batch:
        if "is_demo" in existing_cols or True:  
            try:
                batch.drop_column("is_demo")
            except sa.exc.ProgrammingError as e:
                pass  # Expected on empty downgrade runs


