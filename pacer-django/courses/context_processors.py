"""Context processors for the courses app."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest


def instructor_active_runs(request: HttpRequest) -> dict[str, Any]:
    """
    Provide active course runs assigned to the current user as instructor.

    This is used by the sidebar to show per-run navigation entries.
    Only meaningful when the user is an instructor for a specific course,
    so we derive the course from the URL path (slug parameter).
    """
    if not request.user.is_authenticated:
        return {}

    # Try to extract course slug from the URL path
    parts = request.path.split("/")
    slug_index: int | None = None
    for i, part in enumerate(parts):
        if part == "instructor":
            # The slug is one level up at index - 1 (e.g., /courses/java-programmierung/instructor/)
            if i >= 2 and parts[i - 2] == "courses":
                slug_index = i - 1
            break

    if slug_index is None:
        return {}

    course_slug = parts[slug_index]

    # Check if user is an instructor for this course
    from .models import Course, CourseRun, CourseUser

    try:
        course = Course.objects.get(slug=course_slug)
    except (Course.DoesNotExist, Course.MultipleObjectsReturned):
        return {}

    from accounts.utils import get_authenticated_user

    user = None
    try:
        user = get_authenticated_user(request)
    except Exception:
        pass

    if user is None:
        return {}

    # Check instructor status (staff/superuser auto-instructor, or explicit instructor role)
    is_instructor = user.is_staff or user.is_superuser
    if not is_instructor:
        try:
            cu = CourseUser.objects.get(user=user, course=course, is_instructor=True)
            is_instructor = True
        except (CourseUser.DoesNotExist, CourseUser.MultipleObjectsReturned):
            # Could be multiple - check any matches
            is_instructor = CourseUser.objects.filter(
                user=user, course=course, is_instructor=True
            ).exists()

    if not is_instructor:
        return {}

    # Get active runs assigned to this user as instructor
    from django.db.models import Q

    active_runs = (
        CourseRun.objects.filter(
            course=course,
            status="active",
            instructor=user,
        )
        .order_by("-start_date")
    )

    return {"instructor_active_runs": active_runs}
