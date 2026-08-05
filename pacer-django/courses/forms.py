"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from django import forms
from django.core.exceptions import ValidationError

from accounts.models import User

from .models import CourseRun, CourseUser


class CourseRunForm(forms.ModelForm):
    class Meta:
        model = CourseRun
        fields = ["title", "semester", "study_program", "course_level", "instructor", "status", "start_date", "end_date", "weeks", "excluded_weeks", "test_date_count"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}), "end_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args: object, course: object = None, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        course_user_ids = CourseUser.objects.filter(course=course, is_instructor=True).values_list("user_id", flat=True)
        candidate_ids = set(User.objects.filter(is_staff=True).values_list("id", flat=True))
        candidate_ids.update(course_user_ids)
        self.fields["instructor"].queryset = User.objects.filter(id__in=candidate_ids).order_by("username")
        self.fields["instructor"].label = "Instructor"

    def clean_semester(self) -> str:
        semester = self.cleaned_data.get("semester") or ""
        status = self.cleaned_data.get("status")
        if status != CourseRun.Status.DEMO and not re.fullmatch(r"\d{4}-(SS|WS)", semester):
            raise ValidationError("Semester must look like 2026-WS or 2026-SS.")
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
