"""Convert test results from points to percentage scale

Revision ID: 002
Revises: 001
Create Date: 2026-08-01 00:00:00.000000

"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from alembic.context import Context

logger = logging.getLogger(__name__)

# Test scale divisors by running number (test position in the course)
TEST_SCALE_DIVISORS = {1: 60.0, 2: 60.0, 3: 30.0, 4: 60.0, 5: 60.0, 6: 30.0}


def upgrade() -> None:
    """Convert existing points values to percentages and rename the column."""
    connectable = getattr(context.config, "args", {}).get("config")
