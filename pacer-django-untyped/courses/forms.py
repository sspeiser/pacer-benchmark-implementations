"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """Create/edit form for a course run."""

    title = forms.CharField(
        label="Title",
        widget=forms.TextInput(attrs={"type": "text"}),
        max_length=255,
    )
    semester = forms.CharField(
        label="Semester",
        widget=forms.TextInput(attrs={"type": "text"}),
        required=False,
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select,
    )

    # The instructor is provided by the view from the course context.
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=get_user_model().objects.none(),  # set in __init__
        required=False,
        widget=forms.Select,
    )

    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select,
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
        max_value=52,
        widget=forms.NumberInput(attrs={"type": "number"}),
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Comma-separated week numbers (e.g., 1,7,15). Empty for none.",
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        max_value=30,
        widget=forms.NumberInput(attrs={"type": "number"}),
    )

    def __init__(self, *args, instructor_qs=None, **kwargs):
        super().__init__(*args, **kwargs)
        if instructor_qs is not None:
            self.fields["instructor"].queryset = instructor_qs

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status")
        semester = cleaned_data.get("semester", "")

        # Semester format rule applies only to non-Demo runs.
        if status != "demo" and semester:
            if not SEMESTER_PATTERN.match(semester):
                raise forms.ValidationError(
                    {"semester": "Semester must look like 2026-WS or 2026-SS."}
                )

        # Parse excluded_weeks into an integer list
        excluded_str = cleaned_data.get("excluded_weeks", "")
        if excluded_str.strip():
            try:
                parts = [int(x.strip()) for x in excluded_str.split(",") if x.strip()]
                cleaned_data["excluded_weeks"] = sorted(parts)
            except ValueError:
                raise forms.ValidationError(
                    {"excluded_weeks": "Excluded weeks must be comma-separated integers."}
                )
        else:
            cleaned_data["excluded_weeks"] = []

        return cleaned_data


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        skip_date_1/2/3: Optional dates to skip
    """

    first_date = forms.DateField(
        label="First date", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="First time", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval",
        min_value=1,
        max_value=30,
        widget=forms.NumberInput(attrs={"type": "number"}),
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates to generate",
        min_value=1,
        max_value=30,
        widget=forms.NumberInput(attrs={"type": "number"}),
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

    def get_skip_dates(self):
        """
        Get all specified skip dates as a set.

        Returns:
            Set of dates to skip during test date generation
        """
        skip_dates = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates
