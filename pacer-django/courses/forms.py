"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django import forms

from courses.models import CourseRun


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


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Form for creating and editing course runs.

    Collects identity information: semester, study_program, course_level,
    instructor, status. Also manages scheduling parameters.

    Attributes:
        semester: Semester identification (e.g., 'Fall 2025')
        study_program: Academic program affiliation
        course_level: Introductory/Intermediate/Advanced
        instructor: Primary instructor name
        status: Planning/Active/Completed/Archived
        title: Human-readable run title
        start_date: Running period start (required)
        end_date: Running period end  (required)
    """

    class Meta:
        model = CourseRun
        fields = [
            "semester",
            "study_program",
            "course_level",
            "instructor",
            "status",
            "title",
            "start_date",
            "end_date",
        ]
        widgets = {
            "semester": forms.TextInput(
                attrs={"placeholder": "e.g., Fall 2025"}
            ),
            "study_program": forms.TextInput(
                attrs={"placeholder": "e.g., Computer Science"}
            ),
            "course_level": forms.Select(attrs={}),
            "instructor": forms.TextInput(
                attrs={"placeholder": "e.g., Dr. Alan Turing"}
            ),
            "status": forms.Select(attrs={}),
            "title": forms.Textarea(attrs={"rows": 1}),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }
        labels = {
            "semester": "Semester",
            "study_program": "Study Program",
            "course_level": "Course Level",
            "instructor": "Instructor",
            "status": "Status",
            "title": "Title",
            "start_date": "Start Date",
            "end_date": "End Date",
        }

    def clean(self) -> Any:
        cleaned_data = super().clean()
        if cleaned_data is None:
            return cleaned_data
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")

        if start_date and end_date and end_date <= start_date:
            raise forms.ValidationError(
                "End date must be after start date."
            )

        return cleaned_data
