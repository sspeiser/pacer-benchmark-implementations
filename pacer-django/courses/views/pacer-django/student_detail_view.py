"""Student detail views for instructors - read-only participant profile pages."""


def _get_enrolled_course_runs(  # noqa: C901,max-complexity=25
    user_id, course_obj=None, enrolled_run_ids_query_set=None, enrollments_qs_list=None
):
    """Return list of CourseRun objects this student is enrolled in.

    Args:
        user_id: The participant's user ID (int)
        course_obj: Optional Course object to filter runs for this specific course
        enrolled_run_ids_query_set: If provided, use existing query set instead of rebuilding from models

    Returns: List of active/completed course run objects ordered by start_date descending or sequence field if available.
    """


def _get_unit_progress_for_student(  # noqa: C901,max-complexity=25
    user_id, units_list=None, progress_lookup_dict_by_uid_pair=None
):
    """Build dictionary mapping unit_id to UnitProgress for one student."""


# The full implementation needs @with_course_context(require_instructor=True) decorator.
