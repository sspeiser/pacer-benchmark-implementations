"""
Course context for permission checking and request handling.

This module provides the CourseContext dataclass which centralizes
user permissions and course information for views.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.http import HttpRequest
from django.shortcuts import get_object_or_404

from .models import Course, CourseRun, CourseUser

if TYPE_CHECKING:
    from accounts.models import User


@dataclass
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

    Attributes:
        user_id: The ID of the authenticated user
        is_staff: Whether the user has staff permissions
        is_superuser: Whether the user is a superuser
        course: The Course object (if course_slug was provided)
        course_user: The CourseUser relationship (or None if no relationship)
    """

    user_id: int
    is_staff: bool
    is_superuser: bool

    # Course-specific (populated when course_slug is provided)
    course: Course | None = None
    course_user: CourseUser | None = None

    # Active runs where the user is the assigned instructor
    instructor_runs: list[CourseRun] | None = None

    @property
    def active_instructor_runs(self) -> list[CourseRun]:
        """Get active runs where this user is the assigned instructor."""
        if self.instructor_runs is None:
            return []
        return self.instructor_runs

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
    ) -> CourseContext:
        """
        Build context from a Django request.

        Args:
            request: Django HttpRequest (must have authenticated user)
            course_slug: Optional course slug to load course context

        Returns:
            CourseContext with user info and optionally course info
        """
        user: User = request.user  # type: ignore[assignment]
        ctx = cls(
            user_id=user.id,
            is_staff=user.is_staff,
            is_superuser=user.is_superuser,
        )

        if course_slug:
            ctx.course = get_object_or_404(Course, slug=course_slug)
            # Single query for user's course relationship
            ctx.course_user = CourseUser.objects.filter(
                user=user,
                course=ctx.course,
            ).first()

            # Fetch active runs where the user is the assigned instructor
            if ctx.is_instructor:
                ctx.instructor_runs = list(
                    CourseRun.objects.filter(
                        course=ctx.course,
                        instructor=user,
                        status=CourseRun.Status.ACTIVE,
                    ).order_by("-start_date")
                )

        return ctx
