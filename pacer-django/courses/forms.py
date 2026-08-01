"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING, Any, cast

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import CourseRun

if TYPE_CHECKING:
    from .models import Course

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


class InstructorChoiceField(forms.ModelChoiceField):  # type: ignore[type-arg]
    """ModelChoiceField whose option text is the user's username."""

    def label_from_instance(self, obj: Any) -> str:
        return str(obj.username)


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """Create/edit form for a course run's identity and scheduling fields."""

    instructor: InstructorChoiceField = InstructorChoiceField(
        queryset=get_user_model().objects.none(),
        required=False,
        empty_label="---------",
        help_text="Every staff user and every instructor of the course.",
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
            "excluded_weeks",
            "test_date_count",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "excluded_weeks": forms.TextInput(
                attrs={
                    "placeholder": '[3, 7] — leave empty for none',
                }
            ),
        }

    def __init__(self, *args: Any, course: Course | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if course is not None:
            users = get_user_model().objects.filter(
                Q(is_staff=True)
                | Q(course_users__course=course, course_users__is_instructor=True)
            )
            # The currently assigned instructor, if any, is always an option.
            instance = self.instance
            if instance is not None and instance.instructor_id:
                users = users | get_user_model().objects.filter(pk=instance.instructor_id)
            instructor_field = cast(InstructorChoiceField, self.fields["instructor"])
            instructor_field.queryset = users.distinct()

    def clean_excluded_weeks(self) -> list[int]:
        """Default an empty input to an empty list."""
        value = self.cleaned_data.get("excluded_weeks")
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [int(item) for item in value]
        return []

    def clean(self) -> dict[str, Any]:
        """Enforce the semester format for every status except Demo."""
        cleaned_data = super().clean()
        assert cleaned_data is not None
        semester = (cleaned_data.get("semester") or "").strip()
        status = cleaned_data.get("status")
        if status != CourseRun.Status.DEMO and semester and not SEMESTER_RE.fullmatch(semester):
            self.add_error("semester", SEMESTER_ERROR)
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
