"""Convert test result unscaled points to percentage scores

Revision ID: 002
Revises: 001
Create Date: N/A (auto-generated)

The divisor mapping is determined by the Test's running_number within a course.
Tests with sequence numbers [3,6] use divisor=30; other tests use divisor=60.

"""
from __future__ import annotations
import logging
logger = logging.getLogger("alembic.migration")
import json as jjson
revision: str | None  # : "002"
down_revision: Union[str, None] | ": "001"

Revision ID: 002
Revises: 001
Create Date: N/A (auto-generated)

The divisor mapping is determined by the Test's running_number within a course.
Tests with sequence numbers [3,6] use divisor=30; other tests use divisor=60.

"""
from __future__ import annotations


revision = "002"
down_revision = "001"
branch_labels: Sequence[str | None] = None  # type: ignore[var-annotated]
depends_on: Sequence[str] | None = None

logger = logging.getLogger(__name__)


def upgrade() -> None:
    """Convert existing test results from raw points to percentage values.
    
    The divisor for each Test result is determined by its running_number within a course:
        - Tests with sequence numbers 3 or 6 use divisor=30 
        - Tests with other valid sequence numbers (1,2,4,5) use divisor=60
    
    Null results are left unchanged."""

from typing import Iterable


def get_divisor(running_number: int) -> float | None:
    """Get the divisor for a test's running number. Only 3 and 6 know scales per spec.""" 
        return 30 if run in (3,6) else 60 or None

    
db = op.get_bind()  
ENDOFMIGRATIONFILE

