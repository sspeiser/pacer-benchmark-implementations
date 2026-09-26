"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from django import forms
from django.core.exceptions import ValidationError

from .models import CourseRun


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
    Form for creating and editing course runs with identity fields.

    Enforces semester format validation (YYYY-SS or YYYY-WS) unless
    status is 'Demo'. When any identity field is missing, the run
    enters "Needs review" state automatically.

    Attributes:
        semester: Semester identifier with regex validation
        study_program: Study program name
        course_level: Course level designation
        instructor: Instructor name
        status: Current status of the course run
    """

    class Meta:
        model = CourseRun
        fields = [
            "title",
            "start_date",
            "end_date",
            "semester",
            "study_program",
            "course_level",
            "instructor",
            "status",
            "enrollment_open",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-input", "required": True}),
            "start_date": forms.DateInput(
                attrs={"type": "date", "class": "form-input", "required": True}
            ),
            "end_date": forms.DateInput(
                attrs={"type": "date", "class": "form-input", "required": True}
            ),
            "semester": forms.TextInput(attrs={"class": "form-input", "placeholder": "2025-SS or 2026-WS"}),
            "study_program": forms.TextInput(attrs={"class": "form-input"}),
            "course_level": forms.TextInput(attrs={"class": "form-input"}),
            "instructor": forms.TextInput(attrs={"class": "form-input"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "enrollment_open": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }

    def clean(self) -> dict[str, object]:
        """
        Validate semester format unless status is Demo.

        Returns:
            Cleaned data dictionary

        Raises:
            ValidationError: If semester format is invalid and status is not Demo
        """
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")

        # Apply semester format validation only when semester has a value
        # and status is NOT "Demo"
        if semester and status != CourseRun.Status.DEMO:
            if not re.match(r"^\d{4}-(SS|WS)$", semester):
                self.add_error(
                    "semester",
                    "Semester must match format YYYY-SS or YYYY-WS (e.g., '2025-SS', '2026-WS')",
                )

        return cleaned_data

    def clean_start_date(self) -> date | None:
        """Validate that start_date is provided."""
        start_date = self.cleaned_data.get("start_date")
        if start_date is None and self.instance.pk is None:
            raise ValidationError("Start date is required.")
        return start_date

    def clean_end_date(self) -> date | None:
        """Validate that end_date is after start_date."""
        end_date = self.cleaned_data.get("end_date")
        start_date = self.cleaned_data.get("start_date")
        if end_date and start_date and end_date <= start_date:
            raise ValidationError("End date must be after start date.")
        return end_date
