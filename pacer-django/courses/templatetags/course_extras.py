"""Custom template filters for courses app."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from django import template

from ..models import Course, CourseRun

if TYPE_CHECKING:
    from accounts.models import User

register = template.Library()


@register.filter
def active_runs_for(course: Course | None, user: User | None) -> list[CourseRun]:
    """
    Active course runs of `course` assigned to `user`.

    Used by the instructor menu to offer a direct entry per run.
    """
    if course is None or user is None or not getattr(user, "is_authenticated", False):
        return []
    return list(
        CourseRun.objects.filter(
            course=course, instructor=user, status=CourseRun.Status.ACTIVE
        ).order_by("-semester", "study_program", "course_level", "id")
    )


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.filter
def pct(value: object) -> str:
    """
    Format a percentage score for display: two decimals, trailing zeros
    trimmed, but always keep one decimal place (75 -> "75.0", 92.5 -> "92.5").
    """
    if value is None:
        return ""
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    number = number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = format(number, "f").rstrip("0").rstrip(".")
    if "." not in text:
        text += ".0"
    return text
