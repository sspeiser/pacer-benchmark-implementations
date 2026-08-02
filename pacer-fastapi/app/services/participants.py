

def get_participant_info_with_next_test(
    db: Session, user_id: int, course_run_ids: list[int] | None = None
) -> tuple[User, TestInfo]:
    """Get a participant with their next not-yet-passed test.

    Returns (user, TestInfo or None). If all tests passed/no available tests in runs, second is None.

    For walk-ins: course_run_ids=None means use ALL non-demo enrollments where this user exists anywhere.
    For existing registrations: pass specific run IDs to filter which test dates/tests are considered "available" for their default next-test selection.

    """
