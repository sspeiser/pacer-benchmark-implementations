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

from .models import Course, CourseRun

if TYPE_CHECKING:
    from django.db.models import QuerySet

    _ModelChoiceFieldBase = forms.ModelChoiceField[User]
    _ModelFormBase = forms.ModelForm[CourseRun]
else:
    _ModelChoiceFieldBase = forms.ModelChoiceField
    _ModelFormBase = forms.ModelForm

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_FORMAT_ERROR = "Semester must look like 2026-WS or 2026-SS."


class UsernameChoiceField(_ModelChoiceFieldBase):
    """Instructor select showing each candidate's username."""

    def label_from_instance(self, obj: User) -> str:
        return obj.username


class CourseRunForm(_ModelFormBase):
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field.
    Semester must match the required format unless the run's status is Demo.
    """

    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Comma-separated week numbers to omit from scheduling",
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

    def __init__(self, *args: Any, course: Course, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.course = course

        candidate_filter = Q(is_staff=True) | Q(
            course_users__course=course, course_users__is_instructor=True
        )
        if self.instance.pk and self.instance.instructor_id:
            candidate_filter |= Q(pk=self.instance.instructor_id)
        candidates: QuerySet[User] = (
            User.objects.filter(candidate_filter).distinct().order_by("username")
        )
        self.fields["instructor"] = UsernameChoiceField(
            queryset=candidates, required=False, label="Instructor"
        )
        if self.instance.pk and self.instance.instructor_id:
            self.fields["instructor"].initial = self.instance.instructor_id

        if self.instance.pk and isinstance(self.instance.excluded_weeks, list):
            self.initial["excluded_weeks"] = ", ".join(
                str(w) for w in self.instance.excluded_weeks
            )

    def clean_excluded_weeks(self) -> list[int]:
        raw = self.cleaned_data.get("excluded_weeks", "") or ""
        raw = raw.strip().strip("[]")
        weeks: list[int] = []
        for part in re.split(r"[,\s]+", raw.strip()):
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be a comma-separated list of week numbers."
                ) from None
        return weeks

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean() or {}
        status = cleaned_data.get("status")
        semester = cleaned_data.get("semester") or ""
        if (
            semester
            and status != CourseRun.Status.DEMO
            and not SEMESTER_PATTERN.match(semester)
        ):
            self.add_error("semester", SEMESTER_FORMAT_ERROR)
        return cleaned_data

    def save(self, commit: bool = True) -> CourseRun:
        run: CourseRun = super().save(commit=False)
        run.course = self.course
        if commit:
            run.save()
        return run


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
