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
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from .models import CourseRun

if TYPE_CHECKING:
    from accounts.models import User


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
    """Form for creating and editing course runs."""

    excluded_weeks = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"type": "text"}),
        help_text="Comma-separated list of week numbers to exclude",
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
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"type": "number", "min": "1"}),
            "test_date_count": forms.NumberInput(attrs={"type": "number", "min": "1"}),
        }

    def __init__(self, *args: object, course: object | None = None, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.course = course

        User = get_user_model()

        # Get staff users and course instructors
        staff_users = User.objects.filter(is_staff=True).values_list("id", flat=True)

        if course:
            from .models import CourseUser

            course_instructors = CourseUser.objects.filter(
                course=course, is_instructor=True
            ).values_list("user_id", flat=True)

            # Combine both lists and remove duplicates
            instructor_ids = set(staff_users) | set(course_instructors)
            self.fields["instructor"].queryset = User.objects.filter(
                id__in=instructor_ids
            ).order_by("username")
        else:
            self.fields["instructor"].queryset = User.objects.filter(
                id__in=staff_users
            ).order_by("username")

        # Make study program and course level optional
        self.fields["study_program"].required = False
        self.fields["course_level"].required = False
        self.fields["instructor"].required = False
        self.fields["semester"].required = False

        # If we're editing an existing instance, populate excluded_weeks from the model
        if self.instance and self.instance.pk and hasattr(self.instance, "excluded_weeks"):
            excluded_weeks_list = self.instance.excluded_weeks
            if excluded_weeks_list:
                self.fields["excluded_weeks"].initial = ",".join(str(w) for w in excluded_weeks_list)

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "").strip() if cleaned_data.get("semester") else ""
        status = cleaned_data.get("status", "")

        # For Demo status, allow any semester value (or no value)
        if status == CourseRun.Status.DEMO:
            pass  # No validation for Demo status
        elif semester and not re.match(r"^\d{4}-(SS|WS)$", semester):
            # For other statuses, if a semester is provided, validate format
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

        return cleaned_data

    def save(self, commit: bool = True) -> CourseRun:
        instance = super().save(commit=False)

        # Handle excluded_weeks conversion from string to list
        excluded_weeks_str = self.cleaned_data.get("excluded_weeks", "")
        if excluded_weeks_str:
            try:
                instance.excluded_weeks = [int(w.strip()) for w in excluded_weeks_str.split(",") if w.strip()]
            except ValueError:
                instance.excluded_weeks = []
        else:
            instance.excluded_weeks = []

        if commit:
            instance.save()
        return instance
