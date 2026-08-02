"""
Course context for permission checking and request handling.

This module provides the CourseContext class which centralizes
user permissions and course information for views.
"""

from django.http import HttpRequest
from django.shortcuts import get_object_or_404

from .models import Course, CourseUser


class CourseContext:
    """
    Request context with user permissions and optional course info.

    This object is populated by the @with_course_context decorator and passed
    to views. It provides a clean interface for checking permissions without
    repeated database queries.

    Usage in views:
        @login_required
        @with_course_context()
        def my_view(request, slug, ctx=None):
            if ctx.is_instructor:
                # show instructor controls
            course = ctx.course  # already fetched

    Usage in templates:
        {% if ctx.is_instructor %}
            <a href="...">Edit Course</a>
        {% endif %}
    """

    def __init__(
        self,
        user_id: int,
        is_staff: bool,
        is_superuser: bool,
        course: Course | None = None,
        course_user: CourseUser | None = None,
    ) -> None:
        self.user_id = user_id
        self.is_staff = is_staff
        self.is_superuser = is_superuser
        # Course-specific (populated when course_slug is provided)
        self.course: Course | None = course
        self.course_user: CourseUser | None = course_user

    @property
    def is_instructor(self) -> bool:
        """Check if user can perform instructor actions on this course."""
        if self.is_staff or self.is_superuser:
            return True
        return self.course_user.is_instructor if self.course_user else False

    @property
    def is_participant(self) -> bool:
        """Check if user is enrolled as a participant."""
        return self.course_user.is_participant if self.course_user else False

    @property
    def has_course_access(self) -> bool:
        """Check if user can view this course."""
        if self.is_staff or self.is_superuser:
            return True
        if not self.course_user:
            return False
        return self.course_user.is_participant or self.course_user.is_instructor

    @property
    def pace(self) -> str | None:
        """Get participant's pace level, if enrolled."""
        if self.course_user and self.course_user.is_participant:
            return self.course_user.pace
        return None

    @classmethod
    def from_request(
        cls, request: HttpRequest, course_slug: str | None = None
    ) -> "CourseContext":
        """
        Build context from a Django request.

        Returns:
            CourseContext with user info and optionally course info
        """
        user = request.user
        # AnonymousUser has no id; use 0 as sentinel (login_required should prevent this)
        uid: int = getattr(user, "id", 0) or 0
        is_staff: bool = getattr(user, "is_staff", False)
        is_superuser: bool = getattr(user, "is_superuser", False)

        ctx = cls(
            user_id=uid,
            is_staff=is_staff,
            is_superuser=is_superuser,
        )

        if course_slug:
            ctx.course = get_object_or_404(Course, slug=course_slug)
            # Single query for user's course relationship
            ctx.course_user = CourseUser.objects.filter(
                user=user,
                course=ctx.course,
            ).first()

        return ctx
