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
from django.db.models import Q

from .models import Course, CourseRun


class CourseRunForm(forms.ModelForm):
    """Create and edit the identity and scheduling details of a course run."""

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
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args: object, course: Course, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        user_model = get_user_model()
        instructor_ids = course.course_users.filter(is_instructor=True).values("user_id")
        candidates = user_model.objects.filter(
            Q(is_staff=True) | Q(id__in=instructor_ids)
        ).order_by("username")
        if self.instance.pk and self.instance.instructor_id:
            candidates = candidates | user_model.objects.filter(id=self.instance.instructor_id)
        self.fields["instructor"].queryset = candidates.distinct().order_by("username")
        self.fields["weeks"].required = False
        self.fields["test_date_count"].required = False
        self.fields["study_program"].widget = forms.Select(
            choices=[("", "---------"), ("BIF", "BIF"), ("BWI", "BWI")]
        )
        self.fields["course_level"].widget = forms.Select(
            choices=[("", "---------"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")]
        )

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester") or ""
        cleaned_data["weeks"] = cleaned_data.get("weeks") or 12
        cleaned_data["test_date_count"] = cleaned_data.get("test_date_count") or 6
        if (
            cleaned_data.get("status") != CourseRun.Status.DEMO
            and not re.fullmatch(r"\d{4}-(SS|WS)", semester)
        ):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")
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
