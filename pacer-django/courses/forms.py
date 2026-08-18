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
from django.db.models import QuerySet

from accounts.models import User

from .models import Course, CourseRun, CourseUser

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

STUDY_PROGRAM_CHOICES = [("BIF", "BIF"), ("BWI", "BWI")]
COURSE_LEVEL_CHOICES = [("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")]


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


def _instructor_candidates(
    course: Course, current_instructor: User | None = None
) -> QuerySet[User]:
    """
    Build the candidate list for a run's assigned instructor.

    Every staff user of the application together with every instructor of
    the course. The run's currently assigned instructor is always included.
    """
    candidate_ids = list(
        User.objects.filter(is_staff=True).values_list("id", flat=True)
    )
    candidate_ids.extend(
        CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list("user", flat=True)
    )
    if current_instructor is not None:
        candidate_ids.append(current_instructor.pk)
    return User.objects.filter(id__in=candidate_ids).order_by("username")


class UsernameModelChoiceField(forms.ModelChoiceField):  # type: ignore[type-arg]
    """A ModelChoiceField whose option text is the candidate's username."""

    def label_from_instance(self, obj: object) -> str:
        return str(getattr(obj, "username", obj))


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and passed via the ``course``
    keyword (used to build the instructor candidate list); it is not a field.

    Semester must match YYYY-SS / YYYY-WS unless the run's status is Demo.
    """

    excluded_weeks = forms.CharField(
        required=False,
        label="Excluded weeks",
        help_text="Week numbers to omit from scheduling, separated by commas (e.g. 3, 7).",
    )

    instructor = UsernameModelChoiceField(
        label="Instructor",
        required=False,
        queryset=User.objects.none(),  # replaced in __init__
        empty_label="—",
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
        labels = {
            "test_date_count": "Test date count",
        }
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "study_program": forms.Select(choices=STUDY_PROGRAM_CHOICES),
            "course_level": forms.Select(choices=COURSE_LEVEL_CHOICES),
            "instructor": forms.Select,
        }

    def __init__(self, *args: Any, course: Course, **kwargs: Any) -> None:
        instance: CourseRun | None = kwargs.get("instance")
        super().__init__(*args, **kwargs)

        instructor_field = self.fields["instructor"]
        if isinstance(instructor_field, UsernameModelChoiceField):
            instructor_field.queryset = _instructor_candidates(
                course,
                instance.instructor if instance is not None else None,
            )

        if instance is not None:
            self.initial["excluded_weeks"] = ", ".join(
                str(week) for week in (instance.excluded_weeks or [])
            )

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean()
        if cleaned_data is None:
            return {}

        status = cleaned_data.get("status")
        semester = (cleaned_data.get("semester") or "").strip()
        if (
            semester
            and status != CourseRun.Status.DEMO
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )
        return cleaned_data

    def clean_excluded_weeks(self) -> list[int]:
        raw = self.cleaned_data.get("excluded_weeks") or ""
        weeks: list[int] = []
        for part in raw.replace(";", ",").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be numbers separated by commas."
                ) from None
        return sorted(set(weeks))
