"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms
from django.core.exceptions import ValidationError


class CourseRunForm(forms.Form):
    """Form for creating or editing a course run."""

    STATUS_CHOICES = [
        ("active", "Active"),
        ("completed", "Completed"),
        ("demo", "Demo"),
    ]

    title = forms.CharField(
        max_length=255,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    semester = forms.CharField(
        max_length=100,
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
        queryset=None,
        required=False,
        widget=forms.Select(),
    )
    status = forms.ChoiceField(
        choices=STATUS_CHOICES,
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
        min_value=1,
        max_value=100,
        widget=forms.NumberInput(),
    )
    excluded_weeks = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    test_date_count = forms.IntegerField(
        initial=6,
        min_value=1,
        max_value=100,
        widget=forms.NumberInput(),
    )

    def __init__(self, *args, **kwargs):
        instructor_ids = kwargs.pop("instructor_ids", None)
        super().__init__(*args, **kwargs)
        if instructor_ids is not None:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            self.fields["instructor"].queryset = User.objects.filter(id__in=instructor_ids)

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("status", "")
        semester = cleaned.get("semester", "")
        # Demo runs are exempt from semester format
        if status == "demo" or not semester:
            return cleaned
        pattern = r"^\d{4}-(SS|WS)$"
        if not re.match(pattern, semester):
            self.add_error("semester", ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            ))
        return cleaned

    @staticmethod
    def get_initial_for_update(instance):
        """Return initial data dict for an existing course run."""
        return {
            "title": instance.title,
            "semester": instance.semester,
            "study_program": instance.study_program,
            "course_level": instance.course_level,
            "instructor": instance.instructor_id,
            "status": instance.status,
            "start_date": instance.start_date,
            "end_date": instance.end_date,
            "weeks": instance.weeks,
            "excluded_weeks": str(instance.excluded_weeks) if instance.excluded_weeks else "",
            "test_date_count": instance.test_date_count,
        }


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
