"""
Instructor corrections of test registrations.

Implements the two structural corrections available on a test date's
record-results page: registering a walk-in participant who showed up but was
not registered, and re-pointing a registration to a different test of the
course. Neither ever touches a score or a pass/fail value.
"""


from courses.models import Test, TestRegistration


def next_not_passed_test(course, user):
    """
    Return the participant's next not-yet-passed test.

    The lowest-numbered test of the course for which the participant has no
    recorded passing result (attended and graded as passed). Failed, missed,
    registered-for and ungraded tests do not count as passed, so they can
    still be a next not-yet-passed test. Returns None when the participant
    has a passing result for every test.
    """
    passed_test_ids = set(
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
            result__attended=True,
            result__passed=True,
        ).values_list("test_id", flat=True)
    )
    for test in Test.objects.filter(course=course).order_by("running_number"):
        if test.id not in passed_test_ids:
            return test
    return None


def next_not_passed_tests_by_user(course, user_ids):
    """
    Map user ids to their next not-yet-passed test (or None).

    Batched form of next_not_passed_test for pages that render the default
    for many participants at once.
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    passed = set(
        TestRegistration.objects.filter(
            test__course=course,
            user_id__in=user_ids,
            result__attended=True,
            result__passed=True,
        ).values_list("user_id", "test_id")
    )
    by_user = {}
    for user_id in user_ids:
        next_test = None
        for test in tests:
            if (user_id, test.id) not in passed:
                next_test = test
                break
        by_user[user_id] = next_test
    return by_user


def register_walk_in(test_date, user, test):
    """
    Register a participant for a test on a date.

    Returns the new TestRegistration, or None when the participant is already
    registered for that test on that date (nothing is changed).
    """
    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        return None
    return TestRegistration.objects.create(user=user, test=test, test_date=test_date)


def move_registration(registration, test):
    """
    Re-point a registration to a different test on the same date.

    Returns True when the test changed. Returns False - changing nothing -
    when the target test is the registration's current test or when the
    participant is already registered for that test on that date.
    """
    if test.id == registration.test_id:
        return False
    if TestRegistration.objects.filter(
        user=registration.user,
        test=test,
        test_date=registration.test_date,
    ).exclude(id=registration.id).exists():
        return False
    registration.test = test
    registration.save()
    return True
