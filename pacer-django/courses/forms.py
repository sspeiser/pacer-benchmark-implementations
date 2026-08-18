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
from django.db.models import Q, QuerySet

from .models import Course, CourseRun, CourseUser

User = get_user_model()

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]  # ModelForm is generic in django-stubs
    """
    Form for creating and editing a course run.

    The course is fixed by the page and not a form field.
    The semester format rule (e.g. 2026-WS) applies to every status except
    Demo, which may use any semester text (or none).
    """

    semester = forms.CharField(label="Semester", required=False, max_length=20)
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "Unspecified"), *CourseRun.StudyProgram.choices],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "Unspecified"), *CourseRun.CourseLevel.choices],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=User.objects.none(),
        required=False,
        empty_label="Unassigned",
    )
    status = forms.ChoiceField(
        label="Status",
        choices=list(CourseRun.Status.choices),
        initial="active",
    )
    start_date = forms.DateField(
        label="Start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", widget=forms.DateInput(attrs={"type": "date"})
    )
    weeks = forms.IntegerField(label="Weeks", min_value=1, initial=12)
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Week numbers to omit from scheduling (e.g. 3, 7).",
    )
    test_date_count = forms.IntegerField(
        label="Test date count", min_value=0, initial=6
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
        self,
        *args: Any,
        course: Course | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.course = course
        instructor_field = cast("forms.ModelChoiceField[Any]", self.fields["instructor"])
        instructor_field.queryset = self.instructor_options()

    def instructor_options(self) -> QuerySet[Any]:
        """
        Every staff user of the application together with every instructor
        of the course; the run's currently assigned instructor, if any,
        is always included as a candidate.
        """
        user_model = get_user_model()
        id_set = set(
            user_model.objects.filter(
                Q(is_staff=True) | Q(is_superuser=True)
            ).values_list("pk", flat=True)
        )
        if self.course is not None:
            id_set.update(
                CourseUser.objects.filter(
                    course=self.course, is_instructor=True
                ).values_list("user_id", flat=True)
            )
        if self.instance and self.instance.pk and self.instance.instructor_id:
            id_set.add(self.instance.instructor_id)
        return user_model.objects.filter(pk__in=id_set).order_by("username")

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        semester = str(cleaned.get("semester") or "").strip()
        # The format rule applies to a run that carries a semester; a run
        # may keep one unset (surfaced separately in the list).
        if (
            cleaned.get("status") != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_RE.match(semester)
        ):
            raise forms.ValidationError(
                {"semester": "Semester must look like 2026-WS or 2026-SS."}
            )
        cleaned["semester"] = semester
        return cleaned

    def clean_excluded_weeks(self) -> list[int]:
        raw = self.cleaned_data.get("excluded_weeks") or ""
        weeks: list[int] = []
        for part in re.split(r"[,\s]+", raw.strip()):
            if not part:
                continue
            if not part.isdigit():
                raise forms.ValidationError(
                    "Excluded weeks must be week numbers separated by spaces or commas."
                )
            number = int(part)
            if number <= 0:
                raise forms.ValidationError(
                    "Excluded week numbers must be positive."
                )
            weeks.append(number)
        return sorted(set(weeks))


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
