"""
View decorators for course access control.

This module provides the @with_course_context decorator which:
1. Creates a CourseContext from the request and course slug
2. Optionally enforces access requirements
3. Passes the context to the view as 'ctx' kwarg
"""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any, ParamSpec, TypeVar

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect

from .context import CourseContext

P = ParamSpec("P")
R = TypeVar("R", bound=HttpResponse)


def with_course_context(
    require_access: bool = True,
    require_instructor: bool = False,
) -> Callable[[Callable[..., R]], Callable[..., R]]:
    """
    Decorator that builds CourseContext and enforces access control.

    This decorator:
    1. Creates a CourseContext from the request and course slug
    2. Optionally enforces access requirements
    3. Passes the context to the view as 'ctx' kwarg

    Usage:
        @login_required
        @with_course_context()
        def course_detail(request, slug, ctx=None):
            # ctx.course is loaded, ctx.is_instructor available
            ...

        @login_required
        @with_course_context(require_instructor=True)
        def edit_course(request, slug, ctx=None):
            # Only instructors/staff can access
            ...

        @login_required
        @with_course_context(require_access=False)
        def course_preview(request, slug, ctx=None):
            # Anyone can see, but ctx still tells you their role
            ...

    Args:
        require_access: If True, user must be participant/instructor/staff (default: True)
        require_instructor: If True, user must be instructor/staff (default: False)

    The decorated view receives:
        - ctx.course: The Course object (already fetched)
        - ctx.course_user: The CourseUser object if user has a relationship
        - ctx.is_instructor: Boolean - can user perform instructor actions?
        - ctx.is_participant: Boolean - is user enrolled as participant?
        - ctx.has_course_access: Boolean - can user view the course?
        - ctx.pace: Participant's pace level or None
        - ctx.is_staff, ctx.is_superuser: User's global permissions

    Returns:
        Decorated view function
    """

    def decorator(view_func: Callable[..., R]) -> Callable[..., R]:
        @wraps(view_func)
        def wrapper(
            request: HttpRequest, slug: str, *args: Any, **kwargs: Any
        ) -> R:
            ctx = CourseContext.from_request(request, course_slug=slug)

            if require_instructor and not ctx.is_instructor:
                raise PermissionDenied("Only instructors can access this.")

            if require_access and not ctx.has_course_access:
                # Redirect rather than 403: course_detail renders the
                # request-access view for non-participants, so this sends
                # them to a page that explains why and lets them ask for access.
                return redirect("courses:detail", slug=slug)

            kwargs["ctx"] = ctx
            return view_func(request, slug, *args, **kwargs)

        return wrapper

    return decorator


def get_instructor_menu_runs(course, user) -> list:
    """
    Get active course runs where the given user is assigned as instructor,
    filtered to a specific course instance.

    Returns a list of CourseRun objects ordered by semester / program / level.
    """
    from courses.models import CourseRun

    return list(
        CourseRun.objects.filter(
            course=course, instructor=user, status="active"
        ).order_by("semester", "study_program", "course_level")
    )
