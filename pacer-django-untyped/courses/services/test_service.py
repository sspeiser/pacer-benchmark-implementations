"""
Service for managing test registrations and identifying next required tests.
"""

from django.core.exceptions import ValidationError
from courses.models import Test, TestRegistration, TestResult


def get_next_not_yet_passed_test(user, course):
    """
    Find the lowest-numbered test in the course for which the user has no passing result.
    A passing result requires attendance and passed=True.
    """
    tests = Test.objects.filter(course=course).order_by("running_number")

    for test in tests:
        # A passing result is one where the participant attended and was graded as having passed.
        reg = TestRegistration.objects.filter(user=user, test=test).select_related("result").first()
        if reg and reg.result and reg.result.attended and reg.result.passed is True:
            continue
        return test

    return None


def add_walk_in(user, test, test_date):
    """
    Register a participant for a test on a specific date.
    Refuses if the participant is already registered for that test on that date.
    """
    if TestRegistration.objects.filter(user=user, test=test, test_date=test_date).exists():
        raise ValidationError(f"The participant is already registered for {test.title} on this date.")

    return TestRegistration.objects.create(user=user, test=test, test_date=test_date)


def change_registration_test(registration, new_test):
    """
    Change which test a registration is for.
    Refuses if it would create a duplicate registration (same user, test, date).
    """
    if registration.test_id == new_test.id:
        return registration

    # Check if user already has a registration for the new test on the same date
    if TestRegistration.objects.filter(
        user=registration.user,
        test=new_test,
        test_date=registration.test_date
    ).exclude(id=registration.id).exists():
        raise ValidationError(f"The participant is already registered for {new_test.title} on this date.")

    registration.test = new_test
    registration.save()
    return registration
