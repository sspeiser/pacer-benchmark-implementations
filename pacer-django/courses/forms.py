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
from django.contrib.auth import get_user_model
from django.db.models import QuerySet

from .models import CourseRun, CourseUser

if TYPE_CHECKING:
    from .models import Course


class CourseRunForm(forms.Form):
    """
    Form for creating or editing a course run.

    Handles identity attributes (semester, study program, course level, instructor)
    and scheduling parameters.
    """

    title = forms.CharField(
        label="Title",
        max_length=255,
    )
    semester = forms.CharField(
        label="Semester",
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "—"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "—"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.TypedChoiceField(
        label="Instructor",
        coerce=int,
        required=False,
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
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 5,7"}),
        help_text="Comma-separated list of week numbers to exclude.",
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        max_value=30,
    )

    SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

    def clean(self) -> dict[str, any]:
        """Cross-field validation: semester format depends on status."""
        cleaned = super().clean()
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", "active")

        if semester and status != "demo" and not self.SEMESTER_RE.match(semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )

        return cleaned

    def __init__(
        self,
        *args: any,
        course: Course,
        instance: CourseRun | None = None,
        **kwargs: any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.course = course
        self.instance = instance
        self._populate_instructor_choices(course)
        if instance:
            self._prefill_from_instance(instance)

    def _populate_instructor_choices(self, course: Course) -> None:
        """
        Instructor candidates: every staff user + every instructor of the course.
        The run's current instructor (if any) is always included.
        """
        User = get_user_model()

        # Collect candidate IDs from both sources
        candidate_ids: set[int] = set()

        # Staff users
        candidate_ids.update(
            User.objects.filter(is_staff=True).values_list("id", flat=True)
        )

        # Course instructors (may not have staff role)
        candidate_ids.update(
            CourseUser.objects.filter(
                course=course, is_instructor=True
            ).values_list("user_id", flat=True)
        )

        # Current run's instructor (if any)
        if self.instance and self.instance.instructor_id is not None:
            candidate_ids.add(self.instance.instructor_id)

        candidates = User.objects.filter(id__in=candidate_ids).order_by("username")

        field = self.fields["instructor"]  # type: ignore[attr-defined]
        field.choices = [("", "—")] + [
            (u.id, u.username) for u in candidates
        ]

    def _prefill_from_instance(self, instance: CourseRun) -> None:
        """Pre-fill form fields from existing instance."""
        self.initial["title"] = instance.title
        self.initial["semester"] = instance.semester or ""
        self.initial["study_program"] = instance.study_program or ""
        self.initial["course_level"] = instance.course_level or ""
        if instance.instructor_id is not None:
            self.initial["instructor"] = instance.instructor_id
        self.initial["status"] = instance.status
        self.initial["start_date"] = instance.start_date
        self.initial["end_date"] = instance.end_date
        self.initial["weeks"] = instance.weeks
        self.initial["excluded_weeks"] = ",".join(
            str(w) for w in (instance.excluded_weeks or [])
        )
        self.initial["test_date_count"] = instance.test_date_count

    def clean_excluded_weeks(self) -> str:
        """Parse excluded weeks string into a comma-separated string."""
        value = self.cleaned_data.get("excluded_weeks", "").strip()
        if not value:
            return ""
        # Just validate it looks like numbers separated by commas
        try:
            parts = [int(x.strip()) for x in value.split(",") if x.strip()]
        except ValueError:
            raise forms.ValidationError("Excluded weeks must be comma-separated numbers.")
        return ",".join(str(p) for p in sorted(parts))

    def get_excluded_weeks_list(self) -> list[int]:
        """Return parsed excluded weeks as a list of ints."""
        value = self.cleaned_data.get("excluded_weeks", "").strip()
        if not value:
            return []
        return [int(x.strip()) for x in value.split(",") if x.strip()]

    def get_instructor_id(self) -> int | None:
        """Return the instructor ID from cleaned data."""
        val = self.cleaned_data.get("instructor")
        if val == "" or val is None:
            return None
        return val


class TestDateGenerationForm(forms.Form):
    """
    Form for generating test dates for a course run.

    Collects scheduling parameters to bulk-create test dates with regular intervals.
    """

    first_date = forms.DateField(
        label="First date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    first_time = forms.TimeField(
        label="First time",
        widget=forms.TimeInput(attrs={"type": "time"}),
    )
    interval = forms.IntegerField(
        label="Interval (weeks between tests)",
        min_value=1,
        max_value=30,
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates",
        min_value=1,
        max_value=30,
    )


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
