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

if TYPE_CHECKING:
    pass


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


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
    """Form for creating and editing a course run."""

    title = forms.CharField(
        max_length=255,
        label="Title",
    )
    semester = forms.CharField(
        max_length=20,
        label="Semester",
        required=False,
        help_text="e.g. 2026-WS or 2026-SS",
    )
    study_program = forms.ChoiceField(
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
        label="Study program",
        required=False,
    )
    course_level = forms.ChoiceField(
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        label="Course level",
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=None,  # set in __init__
        required=False,
        empty_label="—",
    )
    status = forms.ChoiceField(
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        label="Status",
        initial="active",
    )
    start_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        label="Start date",
    )
    end_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        label="End date",
    )
    weeks = forms.IntegerField(
        min_value=1,
        max_value=100,
        initial=12,
        label="Weeks",
    )
    excluded_weeks = forms.CharField(
        initial="",
        required=False,
        label="Excluded weeks",
        help_text="Comma-separated week numbers to exclude (e.g. 3,7)",
    )
    test_date_count = forms.IntegerField(
        min_value=0,
        max_value=100,
        initial=6,
        label="Test date count",
    )

    def __init__(self, *args: object, **kwargs: object) -> None:
        instructor_queryset = kwargs.pop("instructor_queryset", None)
        super().__init__(*args, **kwargs)
        if instructor_queryset is not None:
            self.fields["instructor"].queryset = instructor_queryset

    def clean(self) -> dict[str, object]:
        cleaned = super().clean()
        semester = cleaned.get("semester", "")
        status = cleaned.get("status")
        # Semester format rule only applies to non-Demo runs
        if not (status != "demo" and semester):
            return cleaned
        if not SEMESTER_RE.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )
        return cleaned

    def clean_excluded_weeks(self) -> list[int]:
        raw = self.cleaned_data.get("excluded_weeks", "")
        if not raw or not raw.strip():
            return []
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        try:
            return [int(x) for x in parts]
        except ValueError as exc:
            raise forms.ValidationError(
                "Enter comma-separated numbers."
            ) from exc
