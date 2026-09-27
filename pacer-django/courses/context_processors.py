"""
Context processors for the courses application.

Provides shared template context values.
"""

from __future__ import annotations


def instructor_active_runs(request) -> dict:
    """
    Provide instructor's active course runs to templates.

    If the current user is an instructor of a course being viewed, this returns
    their active runs for sidebar navigation. Falls back to empty list otherwise.
    """
    # This attribute is set by the with_course_context decorator
    runs = getattr(request, "instructor_active_runs", [])
    return {"instructor_active_runs": runs}
