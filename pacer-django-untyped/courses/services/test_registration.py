"""
Test registration service.

Helpers for correcting test registrations from within the app,
e.g. from the record-results page.
"""

from courses.models import Test, TestRegistration


def next_not_yet_passed_test(user, course):
    """
    The lowest-numbered test in the course for which the user has no
    recorded passing result.

    A passing result means the user attended and was graded as having
    passed. Tests that were failed, missed, ungraded or merely
    registered-for do not count as passed.

    Returns the Test, or None if the user has a passing result for
    every test in the course.
    """
    passed_test_ids = set(
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
            result__attended=True,
            result__passed=True,
        ).values_list("test_id", flat=True)
    )
    return (
        Test.objects.filter(course=course)
        .exclude(id__in=passed_test_ids)
        .order_by("running_number")
        .first()
    )
