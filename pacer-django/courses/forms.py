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

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field. Identity
    attributes (semester, study program, course level, instructor) are all
    optional: a run may be missing them (surfaced as Needs review in the
    list). The semester format rule applies to every status except Demo.
    """

    title = forms.CharField(max_length=255, label="Title")
    status = forms.ChoiceField(
        choices=CourseRun.Status.choices,
        label="Status",
        initial=CourseRun.Status.ACTIVE,
    )
    semester = forms.CharField(max_length=50, required=False, label="Semester")
    study_program = forms.ChoiceField(
        choices=CourseRun.StudyProgram.choices,
        required=False,
        label="Study program",
    )
    course_level = forms.ChoiceField(
        choices=CourseRun.CourseLevel.choices,
        required=False,
        label="Course level",
    )
    instructor = forms.ModelChoiceField(
        queryset=User.objects.none(), required=False, label="Instructor"
    )
    start_date = forms.DateField(
        label="Start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", widget=forms.DateInput(attrs={"type": "date"})
    )
    weeks = forms.IntegerField(required=False, min_value=1, label="Weeks", initial=12)
    excluded_weeks = forms.CharField(
        required=False,
        label="Excluded weeks",
        help_text="Comma-separated week numbers to omit from scheduling",
    )
    test_date_count = forms.IntegerField(
        required=False, min_value=1, label="Test date count", initial=6
    )

    def __init__(
        self,
        *args: Any,
        course: Course,
        instance: CourseRun | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.course = course
        self.instance = instance

        # Candidates: every staff user together with every instructor of the
        # course. The run's currently assigned instructor is always included.
        instructor_q = Q(is_staff=True) | Q(
            course_users__course=course, course_users__is_instructor=True
        )
        if instance is not None and instance.instructor_id is not None:
            instructor_q |= Q(pk=instance.instructor_id)
        instructor_field = cast(
            "forms.ModelChoiceField[User]", self.fields["instructor"]
        )
        instructor_field.queryset = (
            User.objects.filter(instructor_q).distinct().order_by("username")
        )

        if instance is not None:
            self.fields["title"].initial = instance.title
            self.fields["status"].initial = instance.status
            self.fields["semester"].initial = instance.semester
            self.fields["study_program"].initial = instance.study_program
            self.fields["course_level"].initial = instance.course_level
            self.fields["instructor"].initial = instance.instructor_id
            self.fields["start_date"].initial = instance.start_date
            self.fields["end_date"].initial = instance.end_date
            self.fields["weeks"].initial = instance.weeks
            self.fields["excluded_weeks"].initial = ", ".join(
                str(week) for week in (instance.excluded_weeks or [])
            )
            self.fields["test_date_count"].initial = instance.test_date_count

    def clean_semester(self) -> str:
        semester = (self.cleaned_data.get("semester") or "").strip()
        status = self.cleaned_data.get("status")
        if (
            semester
            and status != CourseRun.Status.DEMO
            and not SEMESTER_PATTERN.match(semester)
        ):
            raise forms.ValidationError("Semester must look like 2026-WS or 2026-SS.")
        return semester

    @staticmethod
    def _parse_excluded_weeks(raw: str | None) -> list[int]:
        if not raw:
            return []
        weeks: list[int] = []
        for token in re.split(r"[\s,;]+", raw.strip()):
            if token.isdigit():
                weeks.append(int(token))
        return weeks

    def save(self, *, course: Course) -> CourseRun:
        data = self.cleaned_data
        values = {
            "course": course,
            "title": data["title"],
            "semester": data.get("semester") or "",
            "study_program": data.get("study_program") or "",
            "course_level": data.get("course_level") or "",
            "instructor": data.get("instructor"),
            "status": data["status"],
            "start_date": data["start_date"],
            "end_date": data["end_date"],
            "weeks": data.get("weeks") or 12,
            "excluded_weeks": self._parse_excluded_weeks(data.get("excluded_weeks")),
            "test_date_count": data.get("test_date_count") or 6,
        }
        if self.instance is not None:
            for field, value in values.items():
                setattr(self.instance, field, value)
            self.instance.save()
            return self.instance
        return CourseRun.objects.create(**values)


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
