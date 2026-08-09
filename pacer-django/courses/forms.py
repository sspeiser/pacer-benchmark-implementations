"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, cast

from django import forms
from django.db.models import Q

from accounts.models import User

from .models import Course, CourseRun

# A semester is a four-digit year, a hyphen, then uppercase SS (summer) or WS
# (winter), e.g. 2026-WS. This ordering sorts alphabetically into
# chronological order.
SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create or edit a course run and its identity attributes.

    The run's course is fixed by the page and is not a form field. The
    semester format rule is waived for runs whose status is *Demo*: a demo
    run may carry any semester text, or none at all.
    """

    weeks = forms.IntegerField(
        label="Weeks",
        required=False,
        min_value=1,
        max_value=52,
        initial=12,
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        required=False,
        min_value=1,
        max_value=30,
        initial=6,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Comma-separated week numbers to omit from scheduling (e.g. 3, 7).",
        widget=forms.TextInput(attrs={"placeholder": "e.g. 3, 7"}),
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
        }

    def __init__(self, *args: Any, course: Course | None = None, **kwargs: Any) -> None:
        """
        Limit the instructor options to staff users plus course instructors.

        The run's currently assigned instructor (if any) is always included.
        """
        super().__init__(*args, **kwargs)
        if course is not None:
            candidates = (
                User.objects.filter(
                    Q(is_staff=True)
                    | Q(course_users__course=course, course_users__is_instructor=True)
                )
                .distinct()
                .order_by("username")
            )
            current_id = self.instance.instructor_id if self.instance else None
            if current_id is not None and not candidates.filter(pk=current_id).exists():
                candidates = User.objects.filter(pk=current_id) | candidates
            instructor_field = cast(
                forms.ModelChoiceField,  # type: ignore[type-arg]
                self.fields["instructor"],
            )
            instructor_field.queryset = candidates
            instructor_field.empty_label = ""

        if self.instance.pk:
            weeks = self.instance.excluded_weeks or []
            self.initial["excluded_weeks"] = ", ".join(str(week) for week in weeks)

    def clean_excluded_weeks(self) -> list[int]:
        """Parse the comma-separated week numbers into a list of ints."""
        raw = self.cleaned_data.get("excluded_weeks", "")
        if not raw:
            return []
        weeks: list[int] = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be a comma-separated list of week numbers."
                ) from None
        return weeks

    def clean(self) -> dict[str, Any]:
        """Enforce the semester format rule and fill scheduling defaults."""
        cleaned = super().clean() or {}
        if cleaned.get("weeks") is None:
            cleaned["weeks"] = 12
        if cleaned.get("test_date_count") is None:
            cleaned["test_date_count"] = 6
        semester = cleaned.get("semester", "")
        status = cleaned.get("status")
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_PATTERN.match(semester)
        ):
            self.add_error("semester", SEMESTER_ERROR)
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
