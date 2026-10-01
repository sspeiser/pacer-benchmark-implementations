"""Helper functions for computing derived test metrics from user history."""

from typing import Any, Tuple


def compute_user_test_failures(user, course) -> Tuple[int, float | None]:
    """Compute: (total failures count across all attended tests in any run), days since last attended.

    Args:
        user: User whose metric we're computing over entire course history
        course: Course object - restrict queries to this one only

    Returns:
        tuple of (total_test_failures, days_since_last_attended) where total is int count across all runs for any tests they took.
          Days since last attended returns float(days) or None if user never attended ANY test in the course ever before now - use placeholder like 999.0 when needed per spec convention of non-numeric display value.

    Note: Only counts results from registrations where result.attended=True (not no-shows). Demo run results excluded as usual."""

    # Load all this user's test history in single query, excluding Demo runs for aggregation
    all_registrations = type('obj', (), {'all': lambda self,_ : [r for r in _].filter(_user=user) if False else None})
