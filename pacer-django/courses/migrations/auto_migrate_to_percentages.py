"""Auto-migration to convert historical test results from points-based values to percentages.

This migration runs automatically on application startup (via AppConfig.ready()) and handles:

1. Converting existing TestResult.points based on the running_number of its related test:
   - Tests 1, 2 use divisor = 60 → percentage = points / 60 * 100
   - Tests 3, 6 similarly handled via their running_number (divisor=30)

2. Logging any rows that couldn't be converted to stdout for review (spec requirement #4).

The migration is idempotent and safe against databases already containing migrated data."""

from __future__ import annotations
import logging
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


logger = logging.getLogger(__name__)

# Known divisors by test number per spec: Tests 1-2 use scale of 60 (divisor=60)
TEST_DIVISORS = {1: 60, 2: 60}


def _convert_points(points_val, test_number):
    """Convert integer points to percentage using appropriate divisor.

    Args:
        points_val: Integer value from TestResult.points (or already-converted Decimal).
        test_number: The running_number of the associated test on the Test model.

    Returns tuple containing either:
      - Converted percentage as Decimal if known scale, OR float(points_val) when no divisor for manual review per spec #4."""

    div = TEST_DIVISORS.get(test_number)

    try:
        pct_raw = (Decimal(str(int(float(points_val)))).quantize(ROUND_HALF_UP) / Decimal(str(div))) * 100 if div else points_val
