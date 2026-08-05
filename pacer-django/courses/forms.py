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
from django.conf import settings
from django.db.models import Model

if TYPE_CHECKING:
    from accounts.models import User


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """
    Form for creating/editing a course run with identity attributes.
    """

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 2026-WS_BIF_PRO-1"}),
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        max_length=20,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        required=False,
        choices=[("", "—"), ("BIF", "BIF"), ("BWI", "BWI")],
    )
    course_level = forms.ChoiceField(
        label="Course level",
        required=False,
        choices=[("", "—"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
    )
    instructor: Any = forms.ModelChoiceField(
        label="Instructor",
        required=False,
        queryset=None,  # Set dynamically in __init__
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        min_value=1,
        max_value=52,
        widget=forms.NumberInput(attrs={"min": 1, "max": 52}),
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        help_text="Comma-separated week numbers to exclude (e.g. 3,7)",
        widget=forms.TextInput(),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        max_value=30,
        widget=forms.NumberInput(attrs={"min": 0, "max": 30}),
    )

    def __init__(self, *args: Any, course_instructors: list[User] | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if course_instructors is None:
            course_instructors = []
        self.course_instructors = course_instructors
        self._build_instructor_choices()

    def _build_instructor_choices(self) -> None:
        """Build instructor candidate list: staff users + course instructors."""
        from django.apps import apps

        user_model = apps.get_model(*getattr(settings, "AUTH_USER_MODEL", "accounts.User").split("."))
        staff_users = set(user_model.objects.filter(is_staff=True))
        all_candidates = staff_users | set(self.course_instructors)
        instructor_field: Any = self.fields["instructor"]
        instructor_field.queryset = user_model.filter(pk__in=all_candidates).order_by("username")

    def clean(self) -> dict[str, Any]:
        cleaned: dict[str, Any] = super().clean() or {}
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", "active")

        # Demo runs are exempt from semester format validation
        if semester and status != "demo" and not SEMESTER_RE.match(semester):
            self.add_error(
                "semester",
                forms.ValidationError("Semester must look like 2026-WS or 2026-SS."),
            )
        return cleaned

    def get_excluded_weeks(self) -> list[int]:
        """Parse excluded weeks from comma-separated string."""
        raw = self.cleaned_data.get("excluded_weeks", "").strip()
        if not raw:
            return []
        try:
            return [int(x.strip()) for x in raw.split(",") if x.strip()]
        except ValueError:
            return []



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
