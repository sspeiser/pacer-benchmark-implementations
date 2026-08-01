"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from typing import TYPE_CHECKING

from django import forms
from django.conf import settings

if TYPE_CHECKING:
    from accounts.models import User
    from .models import Course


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


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.

    Collects identity attributes (semester, study program, course level,
    instructor), status, and scheduling parameters.
    """

    title = forms.CharField(
        label="Title",
        max_length=255,
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        max_length=50,
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "---"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "---"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=None,  # type: ignore[arg-type]  # Set in __init__
        required=False,
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        min_value=1,
        required=False,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks (comma-separated week numbers)",
        required=False,
        initial="",
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        required=False,
    )

    def __init__(
        self,
        *args: any,
        course: Course | None = None,
        instructor_queryset: any = None,
        **kwargs: any,
    ) -> None:
        super().__init__(*args, **kwargs)
        # Build instructor candidates: staff users + course instructors
        from django.apps import apps

        UserModel = apps.get_model(*settings.AUTH_USER_MODEL.split("."))  # type: ignore[arg-type]

        qs = UserModel.objects.filter(is_staff=True).distinct()
        if course is not None:
            qs = qs | UserModel.objects.filter(
                course_users__course=course,
                course_users__is_instructor=True,
            ).distinct()
        qs = qs.distinct().order_by("username")
        self.fields["instructor"].queryset = instructor_queryset or qs

    def clean(self) -> dict[str, any]:
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "") or ""
        status = cleaned_data.get("status", "active")
        # Demo runs are exempt from the semester format rule
        if status != "demo" and semester:
            if not SEMESTER_PATTERN.match(semester):
                self.add_error("semester", SEMESTER_ERROR)  # type: ignore[union-attr]
        return cleaned_data
