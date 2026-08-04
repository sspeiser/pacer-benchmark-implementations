"""Custom template filters for courses app."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django import template

if TYPE_CHECKING:
    from courses.models import CourseRun, TestRegistration

register = template.Library()


@register.filter
def get_item(dictionary: dict[str, Any] | None, key: str) -> Any:
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.filter
def best_registration(registrations: list[TestRegistration]) -> TestRegistration | None:
    """
    Return the registration with a passing result, or the most recent one.

    Used for cross-run test aggregation: if a user passed a test in any run,
    that pass shows on the Tests page regardless of which run it came from.
    """
    if not registrations:
        return None
    # Prefer a registration with a passing result
    for reg in registrations:
        if hasattr(reg, "result") and reg.result and reg.result.passed:
            return reg
    # Otherwise return the most recent (first in ordering by -registered_at)
    return registrations[0]


@register.simple_tag(takes_context=True)
def instructor_active_runs(
    context: dict[str, Any], course: Any
) -> list[CourseRun]:
    """
    Get Active course runs for a course where the current user is the assigned instructor.

    Used in the sidebar to show per-run navigation entries.
    """
    from courses.models import CourseRun

    user = context.get("user")
    if not user or not getattr(user, "is_authenticated", False):
        return []

    return list(
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor=user,
        ).order_by("-start_date")
    )
