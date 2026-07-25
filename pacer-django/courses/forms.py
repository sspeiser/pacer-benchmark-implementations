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
from django.db.models import Q

from .models import Course, CourseRun

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run through in-application pages.

    The run's course is fixed by the page and is not a form field. The
    instructor candidates are every staff user together with every instructor
    of the course (plus the currently assigned instructor, if any).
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
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args: Any, course: Course | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.course = course

        user_model = get_user_model()
        candidates = Q(is_staff=True)
        if course is not None:
            candidates |= Q(
                course_users__course=course, course_users__is_instructor=True
            )
        queryset = user_model.objects.filter(candidates)
        if self.instance.pk and self.instance.instructor_id:
            queryset |= user_model.objects.filter(pk=self.instance.instructor_id)
        instructor_field = self.fields["instructor"]
        assert isinstance(instructor_field, forms.ModelChoiceField)
        instructor_field.queryset = queryset.distinct().order_by("username")
        instructor_field.required = False
        # Scheduling parameters are not part of a run's identity; when omitted
        # they fall back to the model defaults rather than blocking the save.
        for name in ("weeks", "excluded_weeks", "test_date_count"):
            self.fields[name].required = False

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean() or {}
        status = cleaned_data.get("status")
        semester = cleaned_data.get("semester") or ""
        # Demo runs are exempt from the semester format rule.
        if status != CourseRun.Status.DEMO and not SEMESTER_RE.match(semester):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )
        # Fall back to model defaults for omitted scheduling parameters.
        if cleaned_data.get("weeks") is None:
            cleaned_data["weeks"] = 12
        if cleaned_data.get("test_date_count") is None:
            cleaned_data["test_date_count"] = 6
        if not cleaned_data.get("excluded_weeks"):
            cleaned_data["excluded_weeks"] = []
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
