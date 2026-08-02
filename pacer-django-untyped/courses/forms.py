"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        skip_date_1/2/3: Optional dates to skip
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


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.

    Collects scheduling parameters and allows instructors
    to create or update course runs without using the admin panel.

    Attributes:
        semester: Identifier (e.g., '2025', 'Spring 2026'). Format validated on creation.
        start_date: Start date of the course run
        end_date: End date of the course run
    """

    SEMESTER_PATTERN = re.compile(
        r"^(?:(?:Spring|Summer|Fall|Autumn|Winter)?\s*(?:20\d{2})|(?:20\d{2}))$"
    )

    title = forms.CharField(
        label="Title",
        max_length=255,
        help_text='e.g., "Spring 2026", "Fall 2025"',
    )
    semester = forms.CharField(
        label="Semester",
        max_length=50,
        required=False,
        help_text="Format: '2025', 'Spring 2026' (or any text for Demo runs)",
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
        label="Weeks", min_value=1, max_value=52, initial=12
    )
    test_date_count = forms.IntegerField(
        label="Test date count", min_value=0, max_value=30, initial=6
    )
    is_demo = forms.BooleanField(
        required=False,
        label="Demo run (relaxed semester validation)",
    )

    class Meta:
        model = None  # Not a ModelForm — we use instructor_views logic

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if start and end and end <= start:
            self.add_error("end_date", "End date must be after start date.")

        is_demo = cleaned.get("is_demo", False)
        semester = cleaned.get("semester", "").strip()
        if semester and not is_demo and not self.SEMESTER_PATTERN.match(semester):
            self.add_error(
                "semester",
                "Semester must match the format: 'YYYY' or 'Season YYYY' "
                "(e.g., '2025', 'Spring 2026'). Demo runs skip this check.",
            )

        return cleaned
