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
from django.apps import apps as django_apps

from .models import CourseRun, CourseUser

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """Form for creating and editing course runs."""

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
            "excluded_weeks": forms.TextInput(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        if course is not None:
            self._populate_instructor_choices(course)
        # Set defaults for new instances
        if not self.instance.pk:
            self.fields["status"].initial = CourseRun.Status.ACTIVE
            self.fields["weeks"].initial = 12
            self.fields["test_date_count"].initial = 6
            self.fields["excluded_weeks"].initial = ""

    def _populate_instructor_choices(self, course: Any) -> None:
        """Set instructor choices to staff users + course instructors."""
        user_model = django_apps.get_model("accounts", "User")
        instructor_pks: set[int] = set()

        # All staff users
        for u in user_model.objects.filter(is_staff=True):
            instructor_pks.add(u.pk)

        # All course instructors (may not be staff)
        for cu in CourseUser.objects.filter(course=course, is_instructor=True):
            instructor_pks.add(cu.user_id)

        qs = user_model.objects.filter(pk__in=instructor_pks).order_by("username")
        self.fields["instructor"].queryset = qs

    def clean_semester(self) -> str:
        """Validate semester format (unless status is Demo).

        Note: the actual format check happens in clean() so that we have
        access to the status field at validation time.
        """
        return self.cleaned_data.get("semester", "") or ""

    def clean(self) -> dict[str, Any]:
        """Cross-field validation: semester format depends on status."""
        cleaned = super().clean() or {}
        semester = (cleaned.get("semester") or "").strip()
        status = cleaned.get("status", CourseRun.Status.ACTIVE)

        # Demo runs are exempt from format validation
        if status == CourseRun.Status.DEMO:
            return cleaned

        # If semester is empty, it's allowed (will show as Needs review)
        if not semester:
            return cleaned

        if not SEMESTER_PATTERN.match(semester):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )

        # Return trimmed value
        cleaned["semester"] = semester
        return cleaned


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
