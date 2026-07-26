from __future__ import annotations

from typing import TYPE_CHECKING

from django import template

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course

register = template.Library()


@register.simple_tag
def get_instructor_course_runs(course: Course, user: User):
    """
    Get Active course runs for which the user is the assigned instructor.
    """
    from courses.models import CourseRun

    return CourseRun.objects.filter(
        course=course,
        instructor=user,
        status=CourseRun.Status.ACTIVE
    ).order_by("-semester")
