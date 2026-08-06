from courses.models import Test, TestRegistration


def get_next_not_yet_passed_test(user, course):
    """
    Find the lowest-numbered test in the course for which the user has no passing result.
    A passing result requires both attendance and a 'passed' grade.

    Args:
        user: The user object
        course: The Course object

    Returns:
        The Test object, or None if all tests are passed.
    """
    # Get IDs of tests that have been passed (attended AND graded as passed)
    # We check across ALL registration dates since a pass on any date is sufficient
    passed_test_ids = set(
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
            result__attended=True,
            result__passed=True,
        ).values_list("test_id", flat=True)
    )

    # Find the first test (by running number) that is not in the passed set
    tests = Test.objects.filter(course=course).order_by("running_number")
    for test in tests:
        if test.id not in passed_test_ids:
            return test

    return None
