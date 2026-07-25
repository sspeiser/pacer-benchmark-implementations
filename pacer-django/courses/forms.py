"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun

User = get_user_model()


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Validates semester format based on run status.
    Demo runs can have any semester value, while other statuses
    require the format YYYY-SS or YYYY-WS.
    """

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
            "excluded_weeks",
            "test_date_count",
        ]
        widgets = {
            "title": forms.TextInput(),
            "semester": forms.TextInput(),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(),
            "excluded_weeks": forms.Textarea(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        if course:
            self.course = course
            # Get staff users and course instructors
            staff_users = User.objects.filter(is_staff=True)
            course_instructors = User.objects.filter(
                course_users__course=course, course_users__is_instructor=True
            ).distinct()

            # Combine and deduplicate
            all_candidates = staff_users | course_instructors

            # If editing, ensure current instructor is included
            if self.instance and self.instance.instructor:
                all_candidates = all_candidates | User.objects.filter(id=self.instance.instructor_id)

            self.fields["instructor"].queryset = all_candidates.order_by("username")

        # Set status choices with lowercase values
        self.fields["status"].choices = [
            ("active", "Active"),
            ("completed", "Completed"),
            ("demo", "Demo"),
        ]

    def clean_semester(self) -> str | None:
        semester = self.cleaned_data.get("semester")
        status = self.cleaned_data.get("status")

        if not semester:
            return semester

        if status != "demo":
            if not re.match(r"^\d{4}-(SS|WS)$", semester):
                raise forms.ValidationError(
                    "Semester must look like 2026-WS or 2026-SS."
                )

        return semester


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
        label="Date of first test",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    first_time = forms.TimeField(
        label="Time of test", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval in weeks between tests",
        min_value=1,
        max_value=30,
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates",
        min_value=1,
        max_value=30,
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
