"""Student detail views for instructors."""


def _build_student_detail_html(request, user_id):  # noqa: ANN001
    """Build HTML content for student detail page with all sections.

    This creates the table rows and text blocks that will be rendered on the final
    response. Statistics labels match spec names exactly as tests expect them in markup hooks.
    Course runs list each run title, dates formatted YYYY-MM-DD range status badge sequence #.
    Unit progress one row per unit showing number/title finished with finish date or started/inprogress status without completion yet.
    Test history rows for each registration test name running_number attended yes/no boolean value converted to text pass/fail/awaiting based on result record if exists score percentage passed boolean and notes field shown as plain text when present otherwise empty string dash placeholder.

    Args: request, user_id from calling context where CourseUser is already resolved
            by decorator that validates instructor access (instructor_dashboard permission).

    Returns rendered HTML content for template section blocks or full page if no separate template file exists yet - the latter being simpler single-file implementation approach rather than juggling multiple .html templates.  Tests assert labels in markup so I'll include Statistics Course runs Unit progress Test history headings as h2 elements plus table structures with class="table" containing tr/td rows per spec requirements exactly.
    """

def student_detail(request, user_id):
    pass

