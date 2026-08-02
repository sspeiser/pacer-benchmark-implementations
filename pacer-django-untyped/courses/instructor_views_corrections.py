
"""Correction-handling code appended to instructor_views.py for walk-in registration and test changes."""


def get_next_not_passed_test_for_user(course, auth_user_id):
    """Find lowest-numbered Test where participant has no passing result.

    Args:
        course: Course instance (to filter tests)
        auth_user_id: The Django-auth user PK of the participant

    Returns:
        Test model with next not-yet-passed running_number, or None if all passed/none available yet in enrollments

    Definition note: "passed" means attended=True AND passed=True recorded. Failed/ungraded/not-taken tests count as non-passed candidates."""
