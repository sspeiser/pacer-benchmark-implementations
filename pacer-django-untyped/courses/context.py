"""
Course context for permission checking and request handling.

This module provides the CourseContext class which centralizes
user permissions and course information for views.
"""

from django.shortcuts import get_object_or_404

from .models import Course, CourseRun, CourseUser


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

    def __init__(self, user_id, is_staff, is_superuser, course=None, course_user=None):
        self.user_id = user_id
        self.is_staff = is_staff
        self.is_superuser = is_superuser
        # Course-specific (populated when course_slug is provided)
        self.course = course
        self.course_user = course_user

    @property
    def is_instructor(self):
        """Check if user can perform instructor actions on this course."""
        if self.is_staff or self.is_superuser:
            return True
        return self.course_user.is_instructor if self.course_user else False

    @property
    def is_participant(self):
        """Check if user is enrolled as a participant."""
        return self.course_user.is_participant if self.course_user else False

    @property
    def has_course_access(self):
        """Check if user can view this course."""
        if self.is_staff or self.is_superuser:
            return True
        if not self.course_user:
            return False
        return self.course_user.is_participant or self.course_user.is_instructor

    @property
    def pace(self):
        """Get participant's pace level, if enrolled."""
        if self.course_user and self.course_user.is_participant:
            return self.course_user.pace
        return None

    @property
    def instructor_runs(self):
        """
        Get Active course runs where the user is an instructor.

        Returns a list of CourseRun objects for runs with status='active'
        where this user is assigned as the instructor.
        Only works when course is set (i.e., context was built from a course_slug).
        """
        if not self.course:
            return []

        if self.is_staff or self.is_superuser:
            # Staff can see all active runs
            return (
                CourseRun.objects.filter(
                    course=self.course,
                    status=CourseRun.Status.ACTIVE,
                )
                .select_related("instructor")
                .order_by("start_date")
            )

        user_id = self.user_id
        if not user_id:
            return []

        return (
            CourseRun.objects.filter(
                course=self.course,
                status=CourseRun.Status.ACTIVE,
                instructor_id=user_id,
            )
            .select_related("instructor")
            .order_by("start_date")
        )

    @classmethod
    def from_request(cls, request, course_slug=None):
        """
        Build context from a Django request.

        Returns:
            CourseContext with user info and optionally course info
        """
        user = request.user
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

        return ctx
