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
from django.contrib.auth import get_user_model

if TYPE_CHECKING:
    from .models import Course

User = get_user_model()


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


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """
    Form for creating or editing a course run.

    Validates all identity attributes and scheduling parameters.
    Semester format is enforced unless status is Demo.
    """

    title = forms.CharField(
        label="Title", max_length=255,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    semester = forms.CharField(
        label="Semester", max_length=9, required=False,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    study_program = forms.ChoiceField(
        label="Study program", required=False,
        choices=[("", "—")] + [("BIF", "BIF"), ("BWI", "BWI")],
    )
    course_level = forms.ChoiceField(
        label="Course level", required=False,
        choices=[("", "—")] + [("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=User.objects.none(),
        required=False,
        empty_label="—",
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    start_date = forms.DateField(
        label="Start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", widget=forms.DateInput(attrs={"type": "date"})
    )
    weeks = forms.IntegerField(
        label="Weeks", min_value=1, initial=12,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks", required=False, initial="",
        help_text="Comma-separated week numbers to exclude (e.g. 3,7)",
    )
    test_date_count = forms.IntegerField(
        label="Test date count", min_value=0, initial=6,
    )

    def __init__(
        self,
        data: dict | None = None,
        files: dict | None = None,
        course: Course | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        # Extract instance before passing to parent (Form doesn't support it)
        self._instance = kwargs.pop("instance", None)

        super().__init__(data, files, *args, **kwargs)
        self.course = course

        if course is not None:
            self._build_instructor_choices()

        # Pre-populate excluded_weeks for existing runs
        instance = self._instance
        if instance and hasattr(instance, "excluded_weeks"):
            self.fields["excluded_weeks"].initial = ",".join(
                str(w) for w in (instance.excluded_weeks or [])
            )

    def _build_instructor_choices(self) -> None:
        """Build instructor candidates: staff users + course instructors."""
        if self.course is None:
            return

        from .models import CourseUser

        # Staff users (is_staff or is_superuser)
        staff_ids = User.objects.filter(
            is_staff=True, is_active=True
        ).values_list("id", flat=True)

        # Course instructors
        instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)

        # Combined set
        candidate_ids = set(staff_ids) | set(instructor_ids)

        self.fields["instructor"].queryset = User.objects.filter(
            id__in=candidate_ids, is_active=True
        ).order_by("username")

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "").strip()
        status = cleaned_data.get("status", "active")

        # Validate semester format (unless Demo)
        if semester and status != "demo":
            if not SEMESTER_RE.match(semester):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )

        # Validate date range
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date:
            if end_date < start_date:
                self.add_error(
                    "end_date",
                    "End date must be on or after start date.",
                )

        return cleaned_data

    def parse_excluded_weeks(self) -> list[int]:
        """Parse the excluded_weeks string into a list of integers."""
        raw = (self.cleaned_data.get("excluded_weeks") or "").strip()
        if not raw:
            return []
        try:
            return [int(w.strip()) for w in raw.split(",") if w.strip()]
        except ValueError:
            return []
