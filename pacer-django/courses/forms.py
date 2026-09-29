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
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import CourseRun, CourseUser

if TYPE_CHECKING:
    from .models import Course

User = get_user_model()

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_LABEL = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """
    Create/edit form for a course run.

    Carries a run's identity attributes (semester, study program, course
    level, assigned instructor), its status and its scheduling fields.

    Attributes:
        title: Free-form displayed identifier for the run
        semester: e.g. "2026-WS"; format enforced unless status is Demo
        study_program: BIF / BWI
        course_level: PRO-1 / PRO-2
        instructor: any staff user or instructor of the course
        status: active / completed / demo (default active)
        start_date, end_date: Offering period
        weeks: Number of weeks in the run
        excluded_weeks: Week numbers to omit from scheduling
        test_date_count: Number of test dates in the run
    """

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

    semester = forms.CharField(
        label="Semester",
        max_length=16,
        required=False,
        help_text="e.g. 2026-WS or 2026-SS",
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=CourseRun.StudyProgram.choices,
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=CourseRun.CourseLevel.choices,
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=User.objects.none(),
        required=False,
    )
    status = forms.ChoiceField(
        label="Status",
        choices=CourseRun.Status.choices,
        initial=CourseRun.Status.ACTIVE,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Week numbers to omit from scheduling, e.g. 3, 7",
    )

    def __init__(
        self,
        *args: Any,
        course: Course | None = None,
        **kwargs: Any,
    ) -> None:
        self.course: Course | None = course
        super().__init__(*args, **kwargs)

        # Render the excluded-weeks JSON list as a plain string in the form
        excluded_initial = self.initial.get("excluded_weeks")
        if isinstance(excluded_initial, (list, tuple)):
            self.initial["excluded_weeks"] = (
                ", ".join(str(week) for week in excluded_initial) if excluded_initial else ""
            )

        course_instructor_ids = list(
            CourseUser.objects.filter(course=self.course, is_instructor=True).values_list(
                "user_id", flat=True
            )
        )
        instance = kwargs.get("instance")
        current = getattr(instance, "instructor_id", None)
        if current is not None and current not in course_instructor_ids:
            course_instructor_ids.append(current)
        candidates = User.objects.filter(
            Q(is_staff=True) | Q(id__in=course_instructor_ids)
        ).distinct()
        instructor_model_choice: forms.ModelChoiceField[Any] = self.fields[
            "instructor"
        ]  # type: ignore[assignment]
        instructor_model_choice.queryset = candidates.order_by("username")

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean() or {}
        status = cleaned_data.get("status") or CourseRun.Status.ACTIVE
        semester = str(cleaned_data.get("semester") or "").strip()
        cleaned_data["semester"] = semester
        # Demo runs are exempt from the semester format rule
        if status != CourseRun.Status.DEMO and not SEMESTER_RE.fullmatch(semester):
            self.add_error("semester", SEMESTER_LABEL)
        return cleaned_data

    def clean_excluded_weeks(self) -> list[int]:
        value = self.cleaned_data.get("excluded_weeks") or ""
        value = str(value).strip()
        if value in ("", "[]", "None", "null"):
            return []
        if isinstance(value, (list, tuple)):
            parts = [str(part) for part in value]
        else:
            parts = [part for part in re.split(r"[,\s]+", value) if part]
        weeks: list[int] = []
        for part in parts:
            try:
                weeks.append(int(part))
            except ValueError:
                self.add_error(
                    "excluded_weeks",
                    "Excluded weeks must be week numbers, e.g. 3, 7.",
                )
                return []
        return weeks

    def save(self, commit: bool = True) -> CourseRun:
        if self.course is not None:
            self.instance.course = self.course
        saved = super().save(commit=commit)
        assert isinstance(saved, CourseRun)
        return saved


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
