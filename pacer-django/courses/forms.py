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
from django.contrib.auth import get_user_model

from .models import Course, CourseRun

# Four-digit year, hyphen, uppercase SS (summer) or WS (winter).
SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.Form):
    """
    Create or edit a course run.

    The run's course is fixed by the page's course and is not a form field.
    The instructor choices are every staff user of the application together
    with every instructor of the course, plus the run's current instructor.
    """

    title = forms.CharField(max_length=255)
    semester = forms.CharField(max_length=20, required=False)
    study_program = forms.ChoiceField(
        choices=CourseRun.StudyProgram.choices, required=False
    )
    course_level = forms.ChoiceField(
        choices=CourseRun.CourseLevel.choices, required=False
    )
    instructor = forms.ModelChoiceField(
        queryset=get_user_model().objects.none(), required=False
    )
    status = forms.ChoiceField(
        choices=CourseRun.RunStatus.choices, initial=CourseRun.RunStatus.ACTIVE
    )
    start_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    weeks = forms.IntegerField(required=False, initial=12)
    excluded_weeks = forms.CharField(
        required=False,
        help_text="Week numbers to omit from scheduling, comma-separated (e.g., 1, 7, 15)",
    )
    test_date_count = forms.IntegerField(required=False, initial=6)

    def __init__(
        self,
        *args: Any,
        course: Course | None = None,
        instance: CourseRun | None = None,
        **kwargs: Any,
    ) -> None:
        self.course = course
        self.instance = instance
        super().__init__(*args, **kwargs)

        # Instructor candidates: every staff user plus every course instructor,
        # always including the run's currently assigned instructor.
        user_model = get_user_model()
        instructor_qs = user_model.objects.filter(is_staff=True)
        if self.course is not None:
            instructor_qs = instructor_qs | user_model.objects.filter(
                course_users__course=self.course, course_users__is_instructor=True
            )
        if self.instance is not None and self.instance.instructor_id:
            instructor_qs = instructor_qs | user_model.objects.filter(
                pk=self.instance.instructor_id
            )
        instructor_field = cast(forms.ModelChoiceField, self.fields["instructor"])  # type: ignore[type-arg]
        instructor_field.queryset = instructor_qs.distinct()

    @classmethod
    def for_instance(
        cls,
        instance: CourseRun,
        course: Course | None = None,
        **kwargs: Any,
    ) -> CourseRunForm:
        """Build the form pre-filled from an existing course run."""
        excluded = instance.excluded_weeks or []
        initial = {
            "title": instance.title,
            "semester": instance.semester,
            "study_program": instance.study_program,
            "course_level": instance.course_level,
            "instructor": instance.instructor_id,
            "status": instance.status,
            "start_date": instance.start_date,
            "end_date": instance.end_date,
            "weeks": instance.weeks,
            "excluded_weeks": ", ".join(str(week) for week in excluded),
            "test_date_count": instance.test_date_count,
        }
        return cls(initial=initial, course=course, instance=instance, **kwargs)

    def save(self, *, course: Course, instance: CourseRun | None = None) -> CourseRun:
        """Create or update a course run from the cleaned data."""
        data = self.cleaned_data
        if instance is None:
            instance = CourseRun(course=course)
        instance.course = course
        instance.title = data["title"]
        instance.semester = data["semester"]
        instance.study_program = data["study_program"]
        instance.course_level = data["course_level"]
        instance.instructor = data["instructor"]
        instance.status = data["status"]
        instance.start_date = data["start_date"]
        instance.end_date = data["end_date"]
        instance.weeks = data["weeks"]
        instance.excluded_weeks = data["excluded_weeks"]
        instance.test_date_count = data["test_date_count"]
        instance.save()
        return instance

    def clean_semester(self) -> str | None:
        semester = self.cleaned_data.get("semester") or ""
        status = self.data.get("status")
        if semester and status != CourseRun.RunStatus.DEMO and not SEMESTER_RE.match(
            semester
        ):
            raise forms.ValidationError(SEMESTER_ERROR)
        return semester or None

    def clean_study_program(self) -> str | None:
        value = self.cleaned_data.get("study_program")
        return value or None

    def clean_course_level(self) -> str | None:
        value = self.cleaned_data.get("course_level")
        return value or None

    def clean_weeks(self) -> int:
        value = self.cleaned_data.get("weeks")
        return 12 if value is None else value

    def clean_excluded_weeks(self) -> list[int]:
        raw = self.cleaned_data.get("excluded_weeks") or ""
        weeks: list[int] = []
        for part in str(raw).replace(",", " ").split():
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be week numbers."
                ) from None
        return weeks

    def clean_test_date_count(self) -> int:
        value = self.cleaned_data.get("test_date_count")
        return 6 if value is None else value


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
