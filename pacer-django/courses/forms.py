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
from django.db.models import Q

from .models import CourseRun

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from accounts.models import User
    from courses.models import Course

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run's identity and scheduling fields.

    The run's course is fixed by the page the form is rendered on and is
    not a form field. The semester format rule applies to every status
    except *Demo*, which may carry any semester (or none at all).
    """

    excluded_weeks = forms.CharField(
        required=False,
        label="Excluded weeks",
        help_text="Comma-separated week numbers to omit from scheduling, e.g. 3, 7",
    )

    class Meta:
        model = CourseRun
        fields = [
            "title",
            "status",
            "semester",
            "study_program",
            "course_level",
            "instructor",
            "start_date",
            "end_date",
            "weeks",
            "test_date_count",
        ]

    def __init__(self, *args: Any, course: Course | None = None, **kwargs: Any) -> None:
        """
        Limit the instructor candidates to staff users plus the course's
        instructors, always keeping the run's current instructor.
        """
        self.course = course
        super().__init__(*args, **kwargs)
        current_instructor_id = (
            self.instance.instructor_id if self.instance and self.instance.pk else None
        )
        self.fields["instructor"].queryset = self._instructor_candidates(  # type: ignore[attr-defined]
            course, current_instructor_id
        )

    def _instructor_candidates(
        self, course: Course | None, current_instructor_id: int | None
    ) -> QuerySet[User]:
        """
        Every staff user of the application together with every instructor
        of the course; the run's currently assigned instructor is always
        included so it can never disappear from the select.
        """
        from accounts.models import User

        candidate_ids = set(
            User.objects.filter(
                Q(is_staff=True)
                | Q(is_superuser=True)
                | Q(
                    course_users__course=course,
                    course_users__is_instructor=True,
                )
            ).values_list("id", flat=True)
        )
        if current_instructor_id is not None:
            candidate_ids.add(current_instructor_id)
        return User.objects.filter(id__in=candidate_ids).order_by("username")

    def clean(self) -> dict[str, object]:
        """
        Validate the semester format unless the run's status is *Demo*,
        and parse the comma-separated excluded-week numbers.
        """
        cleaned = super().clean() or {}

        semester = cleaned.get("semester") or ""
        status = cleaned.get("status")
        if semester and status != CourseRun.Status.DEMO and not SEMESTER_RE.match(semester):
            self.add_error("semester", SEMESTER_ERROR)

        excluded_weeks = cleaned.get("excluded_weeks") or ""
        parsed_weeks: list[int] = []
        for part in str(excluded_weeks).split(","):
            part = part.strip()
            if not part:
                continue
            try:
                parsed_weeks.append(int(part))
            except ValueError:
                self.add_error("excluded_weeks", f"Invalid week number: {part}")
        cleaned["excluded_weeks"] = parsed_weeks

        return cleaned

    def save(self, commit: bool = True) -> CourseRun:
        """Save the run, storing the parsed excluded-week list on the model."""
        course_run = cast(CourseRun, super().save(commit=False))
        course_run.excluded_weeks = self.cleaned_data.get("excluded_weeks", [])
        if commit:
            course_run.save()
        return course_run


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
