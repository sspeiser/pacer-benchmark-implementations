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
from django.contrib.auth import get_user_model

from .models import CourseRun

SEMITER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """Form for creating and editing course runs."""

    study_program = forms.ChoiceField(
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
    )
    course_level = forms.ChoiceField(
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
    )
    instructor = forms.ModelChoiceField(  # type: ignore[type-arg]
        queryset=get_user_model().objects.none(),
        required=False,
        empty_label="",
    )

    class Meta:
        model = CourseRun
        fields = [
            "title",
            "semester",
            "study_program",
            "course_level",
            "instructor",
            "status",
            "start_date",
            "end_date",
            "weeks",
            "test_date_count",
        ]
        widgets = {
            "title": forms.TextInput(),
            "semester": forms.TextInput(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        if course is not None:
            # Instructor candidates: every staff user + every instructor of the course
            qs = (
                get_user_model().objects.filter(is_staff=True)
                .union(
                    get_user_model().objects.filter(
                        course_users__is_instructor=True,
                        course_users__course=course,
                    )
                )
                .distinct()
            )
            self.fields["instructor"].queryset = qs  # type: ignore[attr-defined]
        if self.instance and self.instance.pk:
            default_status = str(self.instance.status)
        else:
            default_status = "active"
        self.fields["status"].initial = default_status

    def clean_semester(self) -> str | None:
        semester = self.cleaned_data["semester"]
        if self.cleaned_data["status"] != "demo" and (
            not semester or not SEMITER_RE.match(semester)
        ):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        return str(semester) if semester else None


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


class GenerateTestDatesForm(forms.Form):
    """
    Form for generating test dates (used from the run list and test-dates page).

    Fields use names that the acceptance suite locates by.
    """

    first_date = forms.DateField(
        label="First date", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="First time", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval (weeks)", min_value=1, max_value=30
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates to generate", min_value=1, max_value=30
    )

