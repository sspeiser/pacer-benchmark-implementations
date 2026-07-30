"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date
import re

from django import forms
from django.db import models
from .models import CourseRun

class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run.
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
            "excluded_weeks": forms.TextInput(attrs={"placeholder": "e.g. 5, 10"}),
        }

    def __init__(self, *args, **kwargs):
        course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        # Ensure the instructor select uses usernames as visible text (Requirement UI Fields)
        if 'instructor' in self.fields:
            self.fields['instructor'].label = "Instructor"
            if course:
                from accounts.models import User
                # Candidates: staff users + course instructors
                instructors = User.objects.filter(
                    models.Q(is_staff=True) | models.Q(courseuser__course=course, courseuser__is_instructor=True)
                ).distinct().order_by("username")
                self.fields['instructor'].queryset = instructors

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")

        if status != CourseRun.Status.DEMO:
            if not semester or not re.match(r"^\d{4}-(SS|WS)$", semester):
                self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

        # Convert excluded_weeks from string/list to list of ints if necessary
        excluded = cleaned_data.get("excluded_weeks")
        if isinstance(excluded, str):
            try:
                cleaned_data["excluded_weeks"] = [int(x.strip()) for x in excluded.split(",") if x.strip()]
            except ValueError:
                self.add_error("excluded_weeks", "Excluded weeks must be a comma-separated list of integers.")

        return cleaned_data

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
