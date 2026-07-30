"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date
import re

from django import forms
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
    Form for creating and editing course runs.
    """
    class Meta:
        model = CourseRun
        fields = [
            "title", "semester", "study_program", "course_level",
            "instructor", "status", "start_date", "end_date",
            "weeks", "excluded_weeks", "test_date_count"
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "excluded_weeks": forms.TextInput(attrs={"placeholder": "e.g. 4,7"}),
        }

    def __init__(self, *args, **kwargs):
        # Allow passing instructor queryset from the view
        instructor_qs = kwargs.pop("instructor_qs", None)
        super().__init__(*args, **kwargs)
        if instructor_qs is not None:
            self.fields["instructor"].queryset = instructor_qs

    def clean_excluded_weeks(self):
        data = self.cleaned_data.get("excluded_weeks")
        if not data:
            return []
        if isinstance(data, list):
            return data
        # Convert comma-separated string to list of ints
        try:
            return [int(x.strip()) for x in data.split(",") if x.strip()]
        except ValueError:
            raise forms.ValidationError("Excluded weeks must be a list of numbers separated by commas.")

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")

        if status != "demo" and semester:
            if not re.match(r"^\d{4}-(SS|WS)$", semester):
                self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

        return cleaned_data
