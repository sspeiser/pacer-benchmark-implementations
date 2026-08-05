"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING, Any

from django import forms
from django.db.models import QuerySet

if TYPE_CHECKING:
    from accounts.models import User

    from .models import Course


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


def _get_instructor_candidates(course: Course, current_instructor_id: int | None = None) -> QuerySet[User]:
    """
    Get candidate instructors for a course run.

    Returns every staff user of the application together with every instructor
    of the course. If there is a currently assigned instructor (current_instructor_id),
    ensure they are included regardless of staff/instructor status.
    """
    from accounts.models import User

    from .models import CourseUser as CU  # noqa: N817

    qs = User.objects.filter(is_staff=True)
    # Add course instructors who may not be staff
    course_instructor_ids = (
        CU.objects.filter(course=course, is_instructor=True)
        .values_list("user_id", flat=True)
    )
    qs = qs | User.objects.filter(id__in=course_instructor_ids)
    if current_instructor_id is not None:
        qs = qs | User.objects.filter(id=current_instructor_id)
    return qs.distinct().order_by("username")


class CourseRunForm(forms.Form):
    """
    Form for creating or editing a course run.

    Fields include identity attributes (semester, study program, course level,
    instructor) and scheduling parameters.
    """

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "\u2014"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "\u2014"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    instructor = forms.ChoiceField(
        label="Instructor",
        required=False,
        choices=[("", "—")],  # Set dynamically with empty option
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        min_value=1,
        max_value=52,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        help_text="Comma-separated week numbers to exclude (e.g. 3,7)",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. 3,7"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=1,
        max_value=30,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Accept course and current_run for instructor candidates
        self.course = kwargs.pop("course", None)
        self.current_run = kwargs.pop("current_run", None)
        super().__init__(*args, **kwargs)
        _populate_instructor_field(self)

    def clean_semester(self) -> str:
        """
        Validate semester format (YYYY-SS or YYYY-WS), unless status is Demo.
        """
        semester = self.cleaned_data.get("semester", "") or ""
        if isinstance(semester, str):
            semester = semester.strip()

        status_raw = self.data.get("status") or self.initial.get("status", "active")
        status: str = str(status_raw) if status_raw else "active"

        if not semester:
            return ""  # Empty is allowed (Needs review)

        if status != "demo" and not SEMESTER_PATTERN.match(semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )

        return semester

    def clean_excluded_weeks(self) -> str:
        """
        Parse comma-separated week numbers into a list.
        Returns the raw string (validation only checks if present).
        """
        value_raw = self.cleaned_data.get("excluded_weeks") or ""
        value: str = value_raw.strip() if isinstance(value_raw, str) else value_raw
        if not value:
            return ""
        try:
            [int(w.strip()) for w in value.split(",")]
        except ValueError as exc:
            raise forms.ValidationError("Excluded weeks must be comma-separated numbers.") from exc
        return value

    def clean(self) -> dict[str, Any]:
        """
        Validate date range and cross-field rules.
        """
        cleaned = super().clean() or {}
        start_date = cleaned.get("start_date")
        end_date = cleaned.get("end_date")
        if start_date and end_date and start_date > end_date:
            raise forms.ValidationError(
                {"end_date": "End date must be on or after start date."}
            )
        return cleaned

    def get_parsed_excluded_weeks(self) -> list[int]:
        """
        Parse the excluded_weeks field into a list of integers.
        """
        value = self.cleaned_data.get("excluded_weeks", "").strip()
        if not value:
            return []
        try:
            return [int(w.strip()) for w in value.split(",")]
        except ValueError:
            return []


def _populate_instructor_field(form: CourseRunForm) -> None:
    """
    Populate the instructor field with candidates.
    """
    if form.course is None:
        return
    current_instructor_id = None
    if form.current_run is not None and form.current_run.instructor_id is not None:
        current_instructor_id = form.current_run.instructor_id

    candidates = _get_instructor_candidates(form.course, current_instructor_id)
    form.fields["instructor"].choices = [  # type: ignore[attr-defined]
        ("", "—"),
    ] + [(str(c.id), c.username) for c in candidates]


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
