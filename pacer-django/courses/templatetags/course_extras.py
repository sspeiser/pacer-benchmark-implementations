"""Custom template filters for courses app."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django import template
from django.db.models import QuerySet

if TYPE_CHECKING:
    from .models import Course, CourseRun

register = template.Library()


@register.filter
def get_item(dictionary: dict[Any, Any], key: str) -> Any:
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def instructor_active_runs(course: Any, ctx: Any) -> QuerySet[Any]:  # type: ignore[type-arg]
    """Return Active course runs the current user can access as instructor.

    Shows runs where the user is explicitly assigned as instructor, or runs
    with no instructor assigned (accessible to any course instructor).
    """
    from .models import CourseRun

    if not hasattr(ctx, "is_instructor") or not ctx.is_instructor:
        return CourseRun.objects.none()

    qs = CourseRun.objects.filter(
        course=course,
        status="active",
    )
    # Show runs where user is assigned, or runs with no one assigned
    from django.db.models import Q
    qs = qs.filter(
        Q(instructor_id=ctx.user_id) | Q(instructor__isnull=True)
    )
    return qs.order_by("-start_date")


@register.simple_tag(takes_context=True)
def run_sidebar_class(context: dict[str, Any], run_id: int, tab_prefix: str) -> str:
    """Return 'active' if the active_tab matches this run's prefix."""
    active_tab = context.get("active_tab", "")
    expected = f"{tab_prefix}_{run_id}"
    return "active" if active_tab == expected else ""
