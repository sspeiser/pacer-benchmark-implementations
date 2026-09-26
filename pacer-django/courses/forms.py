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
from django.db.models import Q

from accounts.models import User

from .models import CourseRun

if TYPE_CHECKING:
    from .models import Course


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


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run's identity and scheduling.

    The semester must match ^\\d{4}-(SS|WS)$ unless the run's status is
    Demo, in which case any (or no) semester is accepted.
    """

    semester = forms.CharField(
        label="Semester", required=False, max_length=10
    )
    study_program = forms.ChoiceField(
        label="Study program",
        required=False,
        choices=[("", "—"), *list(CourseRun.StudyProgram.choices)],
    )
    course_level = forms.ChoiceField(
        label="Course level",
        required=False,
        choices=[("", "—"), *list(CourseRun.CourseLevel.choices)],
    )
    instructor = forms.ModelChoiceField(
        label="Instructor", required=False, queryset=User.objects.none()
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Week numbers to omit from scheduling, e.g. 4, 5.",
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

    def __init__(
        self, *args: Any, course: Course | None = None, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        candidates = User.objects.filter(
            Q(is_staff=True)
            | Q(course_users__is_instructor=True)
        )
        if course is not None:
            candidates = candidates | User.objects.filter(
                course_users__course=course, course_users__is_instructor=True
            )
        current_instructor = self.instance.instructor
        if current_instructor is not None:
            candidates = candidates | User.objects.filter(pk=current_instructor.pk)
        instructor_field = self.fields["instructor"]
        if isinstance(instructor_field, forms.ModelChoiceField):
            instructor_field.queryset = candidates.distinct().order_by("username")

        excluded = self.instance.excluded_weeks or []
        self.initial["excluded_weeks"] = ", ".join(str(w) for w in excluded)

    def clean_excluded_weeks(self) -> list[int]:
        raw = ((self.cleaned_data or {}).get("excluded_weeks") or "").replace(",", " ")
        weeks: list[int] = []
        for part in raw.split():
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be week numbers, e.g. 4, 5."
                ) from None
        return weeks

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        semester = (cleaned.get("semester") or "").strip()
        cleaned["semester"] = semester
        status = cleaned.get("status")
        if (
            semester
            and status != CourseRun.Status.DEMO
            and not re.fullmatch(r"\d{4}-(SS|WS)", semester)
        ):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )
        return cleaned
