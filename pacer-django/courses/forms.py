"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from django import forms
from django.contrib.auth import get_user_model

from .models import Course, CourseRun, CourseUser

User = get_user_model()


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


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields match the specification's HTML control contract:
    - title, semester, study_program, course_level, instructor, status
    - start_date, end_date, weeks, excluded_weeks, test_date_count
    """

    SEMESTER_REGEX = re.compile(r"^\d{4}-(SS|WS)$")

    class Meta:
        model = CourseRun
        fields = [
            "title", "semester", "study_program", "course_level",
            "instructor", "status", "start_date", "end_date",
            "weeks", "excluded_weeks", "test_date_count"
        ]
        widgets = {
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"type": "number"}),
            "test_date_count": forms.NumberInput(attrs={"type": "number"}),
        }

    def __init__(self, *args, **kwargs):
        # Extract course from kwargs to filter instructors appropriately
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        # Set up instructor choices: staff users + course instructors
        if self.course:
            self.fields["instructor"].queryset = self._get_instructor_choices()
        
        # Make excluded_weeks not required and clear it after clean for convenience
        self.fields["excluded_weeks"].required = False
        self.fields["excluded_weeks"].widget = forms.TextInput(attrs={"type": "text"})

    def _get_instructor_choices(self):
        """
        Get candidates for instructor assignment.

        Requirements say: every staff user of the application together with
        every instructor of the course. The run's currently assigned instructor,
        if any, is always among the options.
        """
        qs = User.objects.filter(is_staff=True)

        # Add course instructors (even if not staff)
        course_instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)

        qs = qs | User.objects.filter(id__in=course_instructor_ids)

        # Current run's instructor (if any) should be included too
        if self.instance and self.instance.pk and self.instance.instructor:
            qs = qs | User.objects.filter(id=self.instance.instructor_id)

        return qs.distinct().order_by("username")

    def clean_excluded_weeks(self):
        """Handle empty excluded_weeks."""
        value = self.cleaned_data.get("excluded_weeks", "")
        if not value or (isinstance(value, str) and not value.strip()):
            return []
        # If it's already a list (editing an existing run with JSON data)
        if isinstance(value, list):
            return value
        # Try to parse as list from string
        try:
            import json
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
        except (json.JSONDecodeError, TypeError):
            pass
        return []

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "")
        status = cleaned_data.get("status", "active")

        # Validate semester format unless status is demo
        if semester and status != CourseRun.RunStatus.DEMO:
            if not self.SEMESTER_REGEX.match(semester):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )

        return cleaned_data
