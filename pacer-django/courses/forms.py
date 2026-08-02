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
from django.contrib.auth import get_user_model
from django.db.models import Q, QuerySet

from .models import CourseLevel, CourseRun, CourseRunStatus, StudyProgram

if TYPE_CHECKING:
    from .models import Course

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Form for creating and editing a course run.

    Collects the run's identity attributes (semester, study program, course
    level, instructor), its status, and its dates/scheduling parameters.

    The semester format rule (``YYYY-SS`` / ``YYYY-WS``) is enforced for every
    status except *Demo*, which is exempt (Requirement 7).
    """

    semester = forms.CharField(
        required=False,
        max_length=20,
        widget=forms.TextInput(attrs={"placeholder": "2026-WS"}),
    )
    study_program = forms.ChoiceField(
        required=False,
        choices=StudyProgram.choices,
        widget=forms.Select(),
    )
    course_level = forms.ChoiceField(
        required=False,
        choices=CourseLevel.choices,
        widget=forms.Select(),
    )
    instructor = forms.ModelChoiceField(
        required=False,
        queryset=get_user_model().objects.none(),
        widget=forms.Select(),
    )
    status = forms.ChoiceField(
        choices=CourseRunStatus.choices,
        initial=CourseRunStatus.ACTIVE,
        widget=forms.Select(),
    )
    weeks = forms.IntegerField(
        initial=12,
        min_value=1,
        help_text="Number of weeks in this course run (default: 12)",
    )
    test_date_count = forms.IntegerField(
        initial=6,
        min_value=1,
        help_text="Number of test dates in this course run (default: 6)",
    )
    excluded_weeks = forms.CharField(
        required=False,
        help_text="Comma-separated week numbers to omit from scheduling (e.g. 3, 7)",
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
        super().__init__(*args, **kwargs)
        self.course = course
        if course is not None:
            cast(
                "forms.ModelChoiceField[Any]", self.fields["instructor"]
            ).queryset = self._instructor_queryset()
        if self.instance.pk is None:
            self.initial["excluded_weeks"] = ""
        elif self.instance.excluded_weeks:
            self.initial["excluded_weeks"] = ", ".join(
                str(week) for week in self.instance.excluded_weeks
            )
        else:
            self.initial["excluded_weeks"] = ""

    def _instructor_queryset(self) -> QuerySet[Any]:
        """
        Candidates are every staff user together with every instructor of the
        course, plus the run's currently assigned instructor (if any).
        """
        user_model = get_user_model()
        qs = user_model.objects.filter(
            Q(is_staff=True)
            | Q(course_users__course=self.course, course_users__is_instructor=True)
        )
        if self.instance and self.instance.instructor_id:
            qs = qs | user_model.objects.filter(pk=self.instance.instructor_id)
        return qs.distinct().order_by("username")

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean() or {}
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")
        if (
            semester
            and status != CourseRunStatus.DEMO
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")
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
                    f"Excluded weeks must be comma-separated week numbers, got '{part}'."
                ) from None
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
