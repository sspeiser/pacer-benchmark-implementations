from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, Test, TestRegistration, TestResult


def next_unpassed_test(db: Session, user_id: int, course: Course) -> Test | None:
    """Lowest-numbered test of the course for which the user has no passing result.

    A passing result is one recorded against a registration where the user
    attended and was graded as having passed. Failed, missed, ungraded or
    merely registered tests do not count as passed.
    """
    rows = db.execute(
        select(TestRegistration.test_id)
        .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
        .join(Test, Test.id == TestRegistration.test_id)
        .where(
            Test.course_id == course.id,
            TestRegistration.user_id == user_id,
            TestResult.attended.is_(True),
            TestResult.passed.is_(True),
        )
    ).all()
    passed_test_ids = {row[0] for row in rows}
    for test in sorted(course.tests, key=lambda t: t.running_number):
        if test.id not in passed_test_ids:
            return test
    return None
