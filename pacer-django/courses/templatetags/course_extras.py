"""Custom template filters for courses app."""

from typing import Any

from django import template

register = template.Library()


@register.filter
def get_item(dictionary: dict[str, Any] | None, key: str) -> Any:
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.filter
def startswith(text: str, prefix: str) -> bool:
    """Check if text starts with a given prefix."""
    if not text:
        return False
    return str(text).startswith(str(prefix))


@register.simple_tag(takes_context=True)
def instructor_active_runs(context: dict[str, Any]) -> list[dict[str, object]]:
    """Return active course runs where the current user is the assigned instructor.

    Returns a list of dicts with keys: id (int), title (str), tab_key (str).
    """
    request = context.get("request")
    ctx = context.get("ctx")
    if not request or not ctx or not ctx.course:
        return []
    from courses.models import CourseRun

    runs = (
        CourseRun.objects.filter(
            course=ctx.course,
            status="active",
            instructor=request.user,
        )
        .order_by("-start_date")
    )
    return [
        {"id": r.id, "title": r.title, "tab_key": f"run_overview_{r.id}"}
        for r in runs
    ]
