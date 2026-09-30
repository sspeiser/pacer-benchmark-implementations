from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Course, Test, TestRegistration, TestResult


def next_not_passed_test(db: Session, course: Course, user_id: int) -> Test | None:
    """The lowest-numbered test of the course the user has no passing result for.

    A passing result is a recorded result where the user attended and was
    graded as passing. Failed, missed, ungraded or merely registered-for tests
    do not count as passed and can still be the next not-yet-passed test.
    Returns None when the user has a passing result for every test.
    """
    passed_test_ids = {
        row[0]
        for row in db.query(TestRegistration.test_id)
        .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
        .filter(
            TestRegistration.user_id == user_id,
            TestResult.attended.is_(True),
            TestResult.passed.is_(True),
        )
    }
    for test in sorted(course.tests, key=lambda t: t.running_number):
        if test.id not in passed_test_ids:
            return test
    return None


def existing_registration(
    db: Session,
    user_id: int,
    test_id: int,
    test_date_id: int,
) -> TestRegistration | None:
    """The user's registration for this specific test on this date, if any."""
    return (
        db.query(TestRegistration)
        .filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test_id == test_id,
            TestRegistration.test_date_id == test_date_id,
        )
        .first()
    )
