"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import TYPE_CHECKING, Any, cast

from django import forms

from .models import CourseRun

if TYPE_CHECKING:
    from .models import Course


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run's identity and scheduling.

    The run's course is fixed by the page's course and is never a field here.
    The instructor select offers every staff user together with every
    instructor of the course (plus the run's currently assigned instructor,
    if any).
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

    excluded_weeks = forms.CharField(
        required=False,
        label="Excluded weeks",
        help_text="Week numbers to omit from scheduling, e.g. [3, 7]",
        widget=forms.TextInput(attrs={"placeholder": "e.g. [3, 7]"}),
    )

    def __init__(
        self,
        *args: Any,
        course: Course | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        if course is None:
            return
        from accounts.models import User

        candidate_ids = set(
            User.objects.filter(is_staff=True).values_list("id", flat=True)
        )
        candidate_ids.update(
            User.objects.filter(
                course_users__course=course, course_users__is_instructor=True
            ).values_list("id", flat=True)
        )
        current = self.instance.instructor_id
        if current is not None:
            candidate_ids.add(current)
        instructor_field = cast(
            forms.ModelChoiceField, self.fields["instructor"]  # type: ignore[type-arg]
        )
        instructor_field.queryset = User.objects.filter(
            pk__in=candidate_ids
        ).order_by("username")

    def clean_excluded_weeks(self) -> list[int]:
        value = self.cleaned_data.get("excluded_weeks")
        if not value:
            return []
        value = value.strip()
        try:
            parsed = json.loads(value)
        except (json.JSONDecodeError, ValueError):
            try:
                return [int(part.strip()) for part in value.split(",") if part.strip()]
            except ValueError:
                raise forms.ValidationError(
                    "Enter a valid list of week numbers."
                ) from None
        if not isinstance(parsed, list):
            raise forms.ValidationError("Enter a valid list of week numbers.")
        return parsed

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean() or {}
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")
        if (
            semester
            and status != CourseRun.Status.DEMO
            and not SEMESTER_RE.fullmatch(semester)
        ):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )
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
