"""Custom template filters for courses app."""

from decimal import ROUND_HALF_UP, Decimal

from django import template

from courses.models import Course, CourseRun

register = template.Library()


@register.simple_tag
def my_active_runs(course: Course | None, user: object) -> list[CourseRun]:
    """
    Active course runs of the course the given user is the assigned
    instructor of (for the sidebar menu).
    """
    from accounts.models import User

    if not isinstance(user, User) or not user.is_authenticated or course is None:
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
