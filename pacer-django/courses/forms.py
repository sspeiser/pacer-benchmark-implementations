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

from accounts.models import User

from .models import Course, CourseRun

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."

STUDY_PROGRAM_CHOICES = [("BIF", "BIF"), ("BWI", "BWI")]
COURSE_LEVEL_CHOICES = [("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")]


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    r"""
    Form for creating and editing a course run.

    The run's course is fixed by the page and is not a form field.
    The semester, when given, must match ``^\d{4}-(SS|WS)$``;
    a run without a semester (or a *Demo* run with any semester text) is
    allowed and shows up as *Needs review*.
    """

    title = forms.CharField(label="Title", max_length=255)
    semester = forms.CharField(
        label="Semester",
        required=False,
        max_length=20,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=STUDY_PROGRAM_CHOICES,
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=COURSE_LEVEL_CHOICES,
        required=False,
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[
            ("active", "Active"),
            ("completed", "Completed"),
            ("demo", "Demo"),
        ],
        initial="active",
    )
    weeks = forms.IntegerField(label="Weeks", min_value=1, initial=12)
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Comma-separated week numbers, e.g. 3, 7"}),
    )
    test_date_count = forms.IntegerField(label="Test date count", min_value=0, initial=6)

    def __init__(self, *args: Any, course: Course | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Candidates: every staff user together with every instructor of the
        # course. The currently assigned instructor is always offered.
        candidates = User.objects.filter(is_staff=True)
        if course is not None:
            candidates = candidates | User.objects.filter(
                course_users__course=course, course_users__is_instructor=True
            )
        instance = self.instance
        if instance.pk is not None and instance.instructor_id is not None:
            candidates = candidates | User.objects.filter(pk=instance.instructor_id)
        self.fields["instructor"] = forms.ModelChoiceField(
            queryset=candidates.distinct().order_by("username"),
            required=False,
            label="Instructor",
        )
        # Render the run's excluded weeks (stored as a list) as "3, 7".
        if instance.pk is not None:
            excluded = instance.excluded_weeks or []
            self.fields["excluded_weeks"].initial = ", ".join(str(w) for w in excluded)
            self.initial["excluded_weeks"] = ", ".join(str(w) for w in excluded)

    class Meta:
        model = CourseRun
        fields = (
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
        )
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def clean(self) -> dict[str, object]:
        cleaned: dict[str, object] = dict(super().clean() or {})
        status = cleaned.get("status")
        semester = str(cleaned.get("semester") or "").strip()
        if status != "demo" and semester and not SEMESTER_RE.match(semester):
            raise forms.ValidationError(SEMESTER_ERROR)
        cleaned["semester"] = semester
        return cleaned

    def clean_excluded_weeks(self) -> list[int]:
        raw = self.cleaned_data.get("excluded_weeks")
        if isinstance(raw, (list, tuple)):
            parts: list[object] = list(raw)
        else:
            raw = str(raw or "").strip().strip("[]").strip()
            if not raw:
                return []
            parts = [part.strip() for part in re.split(r"[\s,]+", raw) if part.strip()]

        weeks: list[int] = []
        for part in parts:
            try:
                value = int(str(part))
            except ValueError as err:
                raise forms.ValidationError(
                    "Excluded weeks must be week numbers separated by commas, e.g. 3, 7."
                ) from err
            if value < 1:
                raise forms.ValidationError(
                    "Excluded weeks must be week numbers separated by commas, e.g. 3, 7."
                )
            weeks.append(value)
        return weeks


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
