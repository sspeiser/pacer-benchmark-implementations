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
from django.conf import settings
from django.db.models import QuerySet

from .models import CourseRun

if TYPE_CHECKING:
    from accounts.models import User


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating or editing a course run.

    Fields:
        title, semester, study_program, course_level, instructor, status,
        start_date, end_date, weeks, excluded_weeks, test_date_count
    """

    class Meta:
        model = CourseRun
        fields = [
            "title", "semester", "study_program", "course_level",
            "instructor", "status", "start_date", "end_date",
            "weeks", "excluded_weeks", "test_date_count",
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
            "weeks": forms.NumberInput(),
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args: any, **kwargs: any) -> None:
        course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        if course is not None:
            self._set_instructor_choices(course)

        # Ensure study_program and course_level have empty options for unsetting
        self.fields["study_program"].empty_label = "—"
        self.fields["course_level"].empty_label = "—"

        # Default excluded_weeks to empty list if not provided
        if self.instance and not self.instance.pk:
            self.initial.setdefault("excluded_weeks", [])

    def _set_instructor_choices(self, course: any) -> None:  # noqa: ANN401
        """Set instructor choices to staff users + course instructors."""
        from .models import CourseUser

        from accounts.models import User as UserModel

        # Get all staff users
        staff_qs = UserModel.objects.filter(is_staff=True)

        # Get all course instructors
        instructor_user_ids = list(CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list("user_id", flat=True))

        # Union of staff users and course instructors
        all_ids = set(staff_qs.values_list("id", flat=True)) | set(instructor_user_ids)
        candidates = UserModel.objects.filter(id__in=all_ids).distinct().order_by("username")

        self.fields["instructor"].queryset = candidates
        self.fields["instructor"].empty_label = "—"

    def clean(self) -> dict[str, any]:
        """Cross-field validation: semester format depends on status."""
        cleaned = super().clean()
        semester = cleaned.get("semester")
        status = cleaned.get("status", "active")

        # Skip validation if no semester provided
        if not semester or not str(semester).strip():
            return cleaned

        semester_str = str(semester).strip()

        # Demo runs are exempt from format validation
        if status != "demo" and not SEMESTER_PATTERN.match(semester_str):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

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
