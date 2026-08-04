"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date

from django import forms
from django.db import models


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        first_date: Date of the first test
        first_time: Time of day for all tests
        interval: Weeks between tests (1-30)
        number_of_tests: Total tests to generate (1-30)
        skip_date_1/2/3: Optional dates to skip
        remove_existing_test_dates: Clear existing unregistered dates
    """

    first_date = forms.DateField(
        label="Date of first test", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="Time of test", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval in weeks between tests", min_value=1, max_value=30
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates", min_value=1, max_value=30
    )
    skip_date_1 = forms.DateField(
        label="Optional: First skip date",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    skip_date_2 = forms.DateField(
        label="Optional: Second skip date",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    skip_date_3 = forms.DateField(
        label="Optional: Third skip date",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    remove_existing_test_dates = forms.BooleanField(
        label="Remove existing test dates without registrations", required=False
    )

    def get_skip_dates(self) -> set[date]:
        """
        Get all specified skip dates as a set.

        Returns:
            Set of dates to skip during test date generation
        """
        skip_dates: set[date] = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.

    Fields match the spec's form control contract exactly.
    """

    title = forms.CharField(max_length=255, label="Title")
    semester = forms.CharField(
        max_length=9,
        required=False,
        label="Semester",
        help_text="Format: YYYY-WS or YYYY-SS (e.g., 2026-WS)"
    )
    study_program = forms.ChoiceField(
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        label="Study program"
    )
    course_level = forms.ChoiceField(
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        label="Course level"
    )
    instructor = forms.ModelChoiceField(
        queryset=None,  # Will be set in __init__
        required=False,
        empty_label="---------",
        label="Instructor"
    )
    status = forms.ChoiceField(
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        label="Status"
    )
    start_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    weeks = forms.IntegerField(initial=12, label="Weeks")
    test_date_count = forms.IntegerField(initial=6, label="Test date count")

    def __init__(self, *args, course=None, instance=None, **kwargs):
        """
        Initialize form with course-specific instructor queryset.

        Args:
            course: The Course instance for this run (needed to filter instructors)
            instance: Optional CourseRun instance for editing
        """
        super().__init__(*args, **kwargs)
        self.course = course
        self.instance = instance

        if course:
            # Instructor candidates: staff users + instructors of the course
            from accounts.models import User
            from .models import CourseUser

            instructor_user_ids = list(
                CourseUser.objects.filter(
                    course=course, is_instructor=True
                ).values_list("user_id", flat=True)
            )

            self.fields["instructor"].queryset = User.objects.filter(
                models.Q(is_staff=True) | models.Q(id__in=instructor_user_ids)
            ).distinct().order_by("username")

        # Set initial values from instance if editing
        if instance:
            self.initial.update({
                "title": instance.title,
                "semester": instance.semester or "",
                "study_program": instance.study_program or "",
                "course_level": instance.course_level or "",
                "instructor": instance.instructor,
                "status": instance.status,
                "start_date": instance.start_date,
                "end_date": instance.end_date,
                "weeks": instance.weeks,
                "test_date_count": instance.test_date_count,
            })

    def clean_semester(self):
        """Validate semester format unless status is Demo."""
        from django.core.exceptions import ValidationError
        import re

        semester = self.cleaned_data.get("semester", "").strip()
        if isinstance(semester, str) and not semester:
            return None

        # Handle both string and empty values
        semester_str = semester if isinstance(semester, str) else ""

        status = self.cleaned_data.get("status", "")

        # Demo runs are exempt from the semester format rule
        if status == "demo":
            return semester_str or None

        pattern = re.compile(r"^\d{4}-(SS|WS)$")
        if semester_str and not pattern.match(semester_str):
            raise ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )

        return semester_str or None
