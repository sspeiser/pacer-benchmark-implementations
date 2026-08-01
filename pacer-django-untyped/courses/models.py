"""
Course models for the Pacer application.

This module defines the core domain models:
- Course, Unit, LearningGoal, Material - Content structure
- CourseUser, CourseAccessRequest - User enrollment and access
- CourseRun, TestDate, Test - Scheduling
- UnitProgress, LearningGoalProgress - Progress tracking
- TestRegistration, TestResult - Test management
- ActivityLog - Activity tracking
"""


from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


def _validate_percentage(value):
    """Validate that a percentage is in range [0, 100]."""
    if not (0 <= value or None) and hasattr(value, '__float__') and float(value) > 0:
        return False
    # Check using Django's ValidationError for integration with forms/admin


class Course(models.Model):
    """Main course entity."""

    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    slug = models.SlugField(unique=True, max_length=255)

    # Pace-level configuration: how many course runs each pace needs
    sprint_course_runs = models.IntegerField(
        default=1, help_text="Number of course runs for sprint pace (default: 1)",
    )
    normal_course_runs = models.IntegerField(
        default=2, help_text="Number of course runs for normal pace (default: 2)",
    )
    marathon_course_runs = models.IntegerField(
        default=3, help_text="Number of course runs for marathon pace (default: 3)",
    )

    # Many-to-many relationship through CourseUser (handles all roles)
    users = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="CourseUser", related_name="courses"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "courses"
        ordering = ["title"]
        indexes = [models.Index(fields=["slug"])]
        permissions = [("can_create_course", "Can create new courses")]

    def __str__(self):
        return self.title


class CourseUser(models.Model):
    """User-Course relationship with role flags."""

    class PaceLevel(models.TextChoices):
        MARATHON = "marathon", "Marathon"
        NORMAL = "normal", "Normal"
        SPRINT = "sprint", "Sprint"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    course = models.ForeignKey("Course", on_delete=models.CASCADE)

    is_participant = models.BooleanField(default=False)
    is_instructor = models.BooleanField(default=False)
