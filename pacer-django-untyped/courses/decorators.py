"""
View decorators for course access control.

This module provides the @with_course_context decorator which:
1. Creates a CourseContext from the request and course slug
2. Optionally enforces access requirements
3. Passes the context to the view as 'ctx' kwarg
"""


from functools import wraps

from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .context import CourseContext


def with_course_context(
    require_access = True,
    require_instructor = False,
    require_pace = False,
):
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

        @login_required
        @with_course_context(require_pace=True)
        def unit_progress(request, slug, ctx=None):
            # Only participants with a pace level can access
            ...

    Args:
        require_access: Enforce course access (participant or instructor).
        require_instructor: Restrict to instructors / staff / superusers.
        require_pace: Require participant role with a pace level set.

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

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(
            request, slug, *args, **kwargs
        ):
            ctx = CourseContext.from_request(request, course_slug=slug)

            if require_instructor and not ctx.is_instructor:
                raise PermissionDenied("Only instructors can access this.")

            if require_pace and not (ctx.is_participant and ctx.pace):
                return redirect("courses:detail", slug=slug)

            if require_access and not ctx.has_course_access:
                # Redirect rather than 403: course_detail renders the
                # request-access view for non-participants, so this sends
                # them to a page that explains why and lets them ask for access.
                return redirect("courses:detail", slug=slug)

            kwargs["ctx"] = ctx
            return view_func(request, slug, *args, **kwargs)

        return wrapper

    return decorator
