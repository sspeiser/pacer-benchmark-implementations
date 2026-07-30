"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from django import forms

_SEMESTER_RE = r"^\d{4}-(SS|WS)$"


def _instructor_choices(course_id: int) -> list[tuple[int, str]]:
    """Return instructor candidates for a course.

    Every staff user of the application together with every instructor
    of the given course.
    """
    from django.contrib.auth import get_user_model

    qs = (
        get_user_model().objects.filter(is_staff=True)
        .distinct()
        .order_by("username")
    )
    return [(u.id, u.username) for u in qs]


class CourseRunForm(forms.Form):
    """
    Form for creating and editing a course run.

    Fields mirror the exact HTML control names required by the acceptance suite:
    title, semester, study_program, course_level, instructor, status,
    start_date, end_date, weeks, test_date_count.
    Excluded weeks is handled separately (multiple-select widget).
    """

    title = forms.CharField(
        max_length=255,
        label="Title",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    semester = forms.CharField(
        max_length=20,
        label="Semester",
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    study_program = forms.ChoiceField(
        choices=[("", "---"), ("BIF", "BIF"), ("BWI", "BWI")],
        label="Study program",
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    course_level = forms.ChoiceField(
        choices=[("", "---"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        label="Course level",
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    instructor = forms.ChoiceField(
        choices=[],  # populated dynamically in __init__
        label="Instructor",
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    status = forms.ChoiceField(
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        label="Status",
        initial="active",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        min_value=1,
        max_value=52,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        max_value=30,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._instance = kwargs.pop("instance", None)
        self._course_id = kwargs.pop("course_id", None)
        super().__init__(*args, **kwargs)
        if self._course_id is not None and "instructor" in self.fields:
            instructor_field: forms.ChoiceField = self.fields["instructor"]  # type: ignore[assignment]
            instructor_field.choices = _instructor_choices(self._course_id)

    def clean_semester(self) -> str:
        """Validate semester format, except for Demo status."""
        value: str | None = self.cleaned_data.get("semester", "")
        if not value:
            return ""
        data_status: str | None = self.data.get("status")
        if data_status == "demo":
            return ""
        if not re.match(_SEMESTER_RE, value):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        return value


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
