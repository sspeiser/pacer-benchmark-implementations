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

from .models import CourseRun, CourseUser
from accounts.models import User

if TYPE_CHECKING:
    from .models import Course

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field.
    Semester is validated against ``^\\d{4}-(SS|WS)$`` unless the status is
    Demo, in which case the format is not enforced.
    """

    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Week numbers to omit from scheduling, separated by commas (e.g. 3, 7).",
    )
    instructor = forms.CharField(label="Instructor", required=False)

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

    def __init__(self, *args: Any, course: Course | None = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        if course is not None:
            current_instructor = self.instance.instructor
            if not (self.instance and self.instance.pk):
                current_instructor = None
            ids = set(
                User.objects.filter(is_staff=True).values_list("id", flat=True)
            )
            ids |= set(
                CourseUser.objects.filter(course=course, is_instructor=True).values_list(
                    "user_id", flat=True
                )
            )
            candidates = list(
                User.objects.filter(id__in=ids).order_by("username")
            )
            if current_instructor is not None and not any(
                u.id == current_instructor.id for u in candidates
            ):
                candidates.append(current_instructor)
            usernames: list[str] = [u.username for u in candidates]
            self.fields["instructor"].widget = forms.Select(
                choices=[("", "— No instructor —")]
                + [(u, u) for u in sorted(usernames)]
            )
            if current_instructor is not None:
                self.fields["instructor"].initial = current_instructor.username
        excluded = (
            self.instance.excluded_weeks
            if self.instance
            and self.instance.pk
            and isinstance(self.instance.excluded_weeks, list)
            else []
        )
        self.fields["excluded_weeks"].initial = ", ".join(str(w) for w in excluded)

    def clean_instructor(self) -> User | None:
        username = (self.cleaned_data.get("instructor") or "").strip()
        if not username:
            return None
        try:
            return User.objects.get(username=username)
        except User.DoesNotExist:
            raise forms.ValidationError("Select an instructor.") from None

    def clean_excluded_weeks(self) -> list[int]:
        value = (self.cleaned_data.get("excluded_weeks") or "").strip()
        if not value:
            return []
        weeks: list[int] = []
        for part in re.split(r"[,\s]+", value):
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Enter week numbers separated by commas (e.g. 3, 7)."
                ) from None
        return weeks

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean()
        if cleaned is None:
            super_cleaned: dict[str, Any] = {}
        else:
            super_cleaned = cleaned
        status = super_cleaned.get("status")
        semester = (super_cleaned.get("semester") or "").strip()
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")
        return cleaned if cleaned is not None else {}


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
