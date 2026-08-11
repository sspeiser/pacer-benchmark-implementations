from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Course, Test, TestRegistration, TestResult


def next_not_yet_passed_test(
    db: Session, course: Course, user_id: int
) -> Test | None:
    """Return the course's lowest-numbered test without an attended pass."""
    passed_test_ids = {
        test_id
        for (test_id,) in (
            db.query(TestRegistration.test_id)
            .join(TestRegistration.test)
            .join(TestRegistration.result)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == course.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
            )
            .distinct()
            .all()
        )
    }
    return next(
        (test for test in course.tests if test.id not in passed_test_ids),
        None,
    )
