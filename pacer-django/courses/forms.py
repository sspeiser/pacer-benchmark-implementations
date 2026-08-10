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
from django.db.models import Q

from .models import Course, CourseRun

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_FORMAT_ERROR = "Semester must look like 2026-WS or 2026-SS."


class UsernameChoiceField(forms.ModelChoiceField):  # type: ignore[type-arg]
    """Model choice field whose option labels are the candidate's username."""

    def label_from_instance(self, obj: Any) -> str:
        return str(obj.username)


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run.

    The run's course is fixed by the page's course and is not a form field.
    Identity attributes may be left unset (surfaced as "Needs review" in the
    list); the semester format is enforced except for Demo runs.
    """

    semester = forms.CharField(label="Semester", required=False, max_length=20)
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Comma-separated week numbers to omit from scheduling",
    )
    instructor = UsernameChoiceField(
        label="Instructor", queryset=None, required=False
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

        from accounts.models import User as UserModel

        candidates = Q(is_staff=True) | Q(
            course_users__course=course, course_users__is_instructor=True
        )
        if self.instance.pk and self.instance.instructor_id:
            candidates |= Q(pk=self.instance.instructor_id)
        instructor_field = self.fields["instructor"]
        assert isinstance(instructor_field, forms.ModelChoiceField)
        instructor_field.queryset = (
            UserModel.objects.filter(candidates).distinct().order_by("username")
        )

        if self.instance.pk:
            self.initial["excluded_weeks"] = ", ".join(
                str(w) for w in (self.instance.excluded_weeks or [])
            )

    def clean_excluded_weeks(self) -> list[int]:
        raw = (self.cleaned_data.get("excluded_weeks") or "").strip("[] ")
        weeks: list[int] = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Enter week numbers separated by commas."
                ) from None
        return weeks

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        status = cleaned.get("status")
        semester = cleaned.get("semester") or ""
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error("semester", SEMESTER_FORMAT_ERROR)
        return cleaned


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
