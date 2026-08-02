"""
Helper functions for working with course runs.
"""

from .models import CourseRun


def get_active_runs(course):
    """Return active CourseRuns for a course."""
    return CourseRun.objects.filter(
        course=course,
        status=CourseRun.RunStatus.ACTIVE,
    ).order_by("-start_date")


def get_assigned_runs(course):
    """
    Return active CourseRuns assigned to an instructor.

    For the purpose of sidebar navigation and overview pages, this
    returns all ACTIVE runs belonging to the course (the caller is
    guaranteed to be an instructor by the decorator).
    """
    return get_active_runs(course)
