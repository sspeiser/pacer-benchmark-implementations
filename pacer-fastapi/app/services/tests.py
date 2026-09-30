from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Course, Test, TestRegistration, TestResult


def get_next_not_passed_test(db: Session, course: Course, user_id: int) -> Test | None:
    """The lowest-numbered test of the course the user has no passing result for.

    A passing result is one where the participant attended and was graded as
    having passed. A test that was failed, missed, is merely registered-for,
    or is ungraded does not count as passed, and thus can still be the user's
    next not-yet-passed test. Returns None if the user has passed every test.
    """
    tests = sorted(course.tests, key=lambda t: t.running_number)
    if not tests:
        return None

    test_ids = [t.id for t in tests]
    passed_test_ids = {
        row.test_id
        for row in db.query(TestRegistration)
        .join(
            TestResult,
            TestResult.test_registration_id == TestRegistration.id,
        )
        .filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test_id.in_(test_ids),
            TestResult.attended.is_(True),
            TestResult.passed.is_(True),
        )
    }

    for test in tests:
        if test.id not in passed_test_ids:
            return test
    return None
