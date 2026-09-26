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
from django.db.models.query import QuerySet

if TYPE_CHECKING:
    from accounts.models import User

from .models import Course, CourseRun

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field.

    The semester format (e.g. "2026-WS") is enforced for every status except
    Demo, which may have any semester or none at all.
    """

    semester = forms.CharField(required=False, strip=True)
    study_program = forms.ChoiceField(
        required=False,
        choices=CourseRun.StudyProgram.choices,
    )
    course_level = forms.ChoiceField(
        required=False,
        choices=CourseRun.CourseLevel.choices,
    )
    excluded_weeks = forms.CharField(
        required=False,
        strip=True,
        label="Excluded weeks",
        help_text="Week numbers to omit from scheduling, comma-separated (e.g. 4,8)",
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

    def __init__(self, *args: Any, course: Course, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

        instance = self.instance if getattr(self.instance, "pk", None) else None
        self.fields["instructor"] = forms.ModelChoiceField(
            queryset=self._instructor_candidates(course, instance),
            required=False,
            label="Instructor",
            empty_label="—",
        )
        if instance is not None:
            weeks = instance.excluded_weeks or []
            self.initial["excluded_weeks"] = ",".join(str(w) for w in weeks)
        self.fields["start_date"].widget = forms.DateInput(attrs={"type": "date"})
        self.fields["end_date"].widget = forms.DateInput(attrs={"type": "date"})
        self.fields["weeks"].widget = forms.NumberInput(attrs={"step": "1"})
        self.fields["test_date_count"].widget = forms.NumberInput(attrs={"step": "1"})

    @staticmethod
    def _instructor_candidates(course: Course, instance: CourseRun | None) -> QuerySet["User"]:
        """
        Candidates for the assigned-instructor select: every staff user of the
        application together with every instructor of the course. The run's
        currently assigned instructor is always among the options.
        """
        from accounts.models import User

        extra_ids: list[int] = []
        if instance is not None and instance.instructor_id is not None:
            extra_ids.append(instance.instructor_id)
        return (
            User.objects.filter(
                Q(is_staff=True)
                | Q(course_users__course=course, course_users__is_instructor=True)
                | Q(pk__in=extra_ids)
            )
            .distinct()
            .order_by("username")
        )

    def clean_semester(self) -> str | None:
        value = (self.cleaned_data.get("semester") or "").strip()
        status = self.data.get("status") if hasattr(self, "data") else None
        if status == CourseRun.Status.DEMO:
            return value or None
        if not value or not SEMESTER_RE.match(value):
            raise forms.ValidationError(SEMESTER_ERROR)
        return value

    def clean_study_program(self) -> str | None:
        value = self.cleaned_data.get("study_program")
        return value or None

    def clean_course_level(self) -> str | None:
        value = self.cleaned_data.get("course_level")
        return value or None

    def clean_excluded_weeks(self) -> list[int]:
        raw = str(self.cleaned_data.get("excluded_weeks") or "").strip()
        if not raw:
            return []
        # Accept "4,8", "4 8", "[]", "[4, 8]" — i.e. any list of week numbers.
        return [int(match) for match in re.findall(r"\d+", raw)]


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
