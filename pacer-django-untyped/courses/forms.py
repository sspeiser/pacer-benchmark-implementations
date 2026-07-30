"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

User = get_user_model()


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """
    Form for creating and editing a course run's identity attributes.

    Fields: title, semester, study_program, course_level, status, instructor,
    start_date, end_date, weeks, test_date_count.
    """

    title = forms.CharField(
        max_length=255,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    semester = forms.CharField(
        max_length=10,
        required=False,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    study_program = forms.ChoiceField(
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select(),
    )
    course_level = forms.ChoiceField(
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select(),
    )
    instructor = forms.ModelChoiceField(
        queryset=User.objects.all(),
        required=False,
        empty_label="—",
        widget=forms.Select(),
    )
    status = forms.ChoiceField(
        choices=[
            ("active", "Active"),
            ("completed", "Completed"),
            ("demo", "Demo"),
        ],
        initial="active",
        widget=forms.Select(),
    )
    start_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    weeks = forms.IntegerField(
        initial=12,
        widget=forms.NumberInput(attrs={"min": 1}),
    )
    excluded_weeks = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={"type": "text", "placeholder": "comma-separated week numbers"}
        ),
    )
    test_date_count = forms.IntegerField(
        initial=6,
        widget=forms.NumberInput(attrs={"min": 0}),
    )

    def clean_semester(self):
        value = self.cleaned_data["semester"]
        if value == "":
            return value
        if not SEMESTER_RE.match(value):
            raise ValidationError("Semester must look like 2026-WS or 2026-SS.")
        return value


class TestDatesForm(forms.Form):
    """
    Form for generating new test dates.

    Fields: first_date, first_time, interval, number_of_tests.
    """

    first_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    first_time = forms.TimeField(
        widget=forms.TimeInput(attrs={"type": "time"}),
    )
    interval = forms.IntegerField(
        min_value=1,
        max_value=30,
        widget=forms.NumberInput(attrs={"min": 1}),
    )
    number_of_tests = forms.IntegerField(
        min_value=1,
        max_value=30,
        widget=forms.NumberInput(attrs={"min": 1}),
    )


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
