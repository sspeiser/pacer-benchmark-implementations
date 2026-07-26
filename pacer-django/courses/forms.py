"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun as CourseRunModel

if TYPE_CHECKING:
    from .models import Course


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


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


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields: title, semester, study_program, course_level, instructor,
    status, start_date, end_date, weeks, excluded_weeks, test_date_count.
    """

    class Meta:
        model = CourseRunModel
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

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"maxlength": 255}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=9,
        required=False,
        widget=forms.TextInput(attrs={"maxlength": 9, "placeholder": "2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "--"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "--"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=None,  # Set in __init__
        required=False,
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    start_date = forms.DateField(
        label="Start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", widget=forms.DateInput(attrs={"type": "date"})
    )
    weeks = forms.IntegerField(
        label="Weeks", initial=12, min_value=1, required=False
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks (comma-separated)",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 3, 7"}),
        help_text="Comma-separated week numbers to exclude from scheduling",
    )
    test_date_count = forms.IntegerField(
        label="Test date count", initial=6, min_value=0, required=False
    )

    def __init__(
        self,
        *args,
        course: Course | None = None,
        instructor_queryset=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        # Set up instructor queryset: staff users + course instructors
        User = get_user_model()
        if instructor_queryset is not None:
            self.fields["instructor"].queryset = instructor_queryset
        elif course is not None:
            qs = User.objects.filter(is_staff=True)
            course_instructors = User.objects.filter(
                course_users__course=course,
                course_users__is_instructor=True,
            )
            self.fields["instructor"].queryset = qs | course_instructors
        else:
            self.fields["instructor"].queryset = User.objects.none()

        # Parse excluded_weeks for existing instance
        if self.instance and self.instance.pk and self.instance.excluded_weeks:
            self.fields["excluded_weeks"].initial = ", ".join(
                str(w) for w in self.instance.excluded_weeks
            )

    def clean_semester(self):
        """Convert empty semester to None."""
        semester = self.cleaned_data.get("semester", "")
        if not semester:
            return None
        return semester

    def clean_study_program(self) -> str | None:
        """Convert empty selection to None."""
        value = self.cleaned_data.get("study_program", "")
        return value or None

    def clean_course_level(self) -> str | None:
        """Convert empty selection to None."""
        value = self.cleaned_data.get("course_level", "")
        return value or None

    def clean_excluded_weeks(self):
        """Parse comma-separated week numbers into a list of ints."""
        value = self.cleaned_data.get("excluded_weeks", "").strip()
        if not value:
            return []
        try:
            return [int(w.strip()) for w in value.split(",") if w.strip()]
        except ValueError as e:
            raise forms.ValidationError("Excluded weeks must be comma-separated numbers.") from e

    def clean(self):
        """Validate semester format (cross-field: depends on status) and set defaults."""
        cleaned = super().clean()

        # Validate semester format — non-demo runs must match pattern
        semester = cleaned.get("semester")
        status = cleaned.get("status", "active")
        if semester and status != "demo" and not SEMESTER_RE.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )

        # Set defaults for optional scheduling fields
        if not cleaned.get("weeks"):
            cleaned["weeks"] = 12
        if not cleaned.get("test_date_count"):
            cleaned["test_date_count"] = 6
        return cleaned

    def save(self, commit=True):
        """Save with parsed excluded_weeks."""
        instance = super().save(commit=False)
        instance.excluded_weeks = self.cleaned_data["excluded_weeks"]
        if commit:
            instance.save()
        return instance
