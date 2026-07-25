"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import SEMESTER_FORMAT_RE, Course, CourseRun, CourseUser

if TYPE_CHECKING:

    class _CourseRunModelForm(forms.ModelForm[CourseRun]):
        pass
else:
    _CourseRunModelForm = forms.ModelForm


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


class CourseRunForm(_CourseRunModelForm):
    """
    Form for creating/editing a course run's identity attributes and schedule.

    The instructor field's queryset is scoped to the course (every staff user
    plus every instructor of the course); pass `course` to __init__.
    """

    excluded_weeks = forms.CharField(
        required=False,
        label="Excluded weeks",
        help_text="Comma-separated week numbers to exclude from scheduling (e.g. 3, 7)",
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

        if self.instance and self.instance.pk:
            # ModelForm's own model_to_dict-derived initial (a raw list, from
            # the JSONField) takes precedence over field.initial, so it must
            # be overridden here rather than on the field.
            self.initial["excluded_weeks"] = ", ".join(
                str(w) for w in self.instance.excluded_weeks or []
            )

        user_model = get_user_model()
        instructor_ids = CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list("user_id", flat=True)
        candidates = Q(is_staff=True) | Q(id__in=list(instructor_ids))
        if self.instance and self.instance.instructor_id:
            candidates |= Q(id=self.instance.instructor_id)
        instructor_field = self.fields["instructor"]
        assert isinstance(instructor_field, forms.ModelChoiceField)
        instructor_field.queryset = (
            user_model.objects.filter(candidates).distinct().order_by("username")
        )
        instructor_field.empty_label = "---------"

    def clean_excluded_weeks(self) -> list[int]:
        raw = self.cleaned_data.get("excluded_weeks", "").strip()
        if not raw:
            return []
        weeks: list[int] = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError as exc:
                raise forms.ValidationError(
                    "Excluded weeks must be a comma-separated list of numbers."
                ) from exc
        return weeks

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean() or {}
        status = cleaned_data.get("status")
        semester = cleaned_data.get("semester") or ""

        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_FORMAT_RE.match(semester)
        ):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

        return cleaned_data
