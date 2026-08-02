import re

# Read original file
with open('courses/instructor_views.py', 'r') as f:
    lines = f.readlines()

run_overview_code = '''\n\n@login_required
@with_course_context(require_instructor=True)
def run_overview(
    request,
    slug,
    course_run_id,
    ctx = None,
):
    """
    Overview of a specific course run's participants.

    Shows only the users enrolled in THIS RUN with their progress scoped to this run's schedule.
    Each row shows: name/email, unit/test completion counts, failed tests count, next unit/test, and overall status badge.
    Supports CSV export via ?format=csv query parameter.
    """
    assert ctx is not None

    course_run = get_object_or_404(CourseRun, id=course_run_id, course=ctx.course)
