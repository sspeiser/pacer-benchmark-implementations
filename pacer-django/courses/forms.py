"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from django import forms
from django.contrib.auth import get_user_model


class CourseRunForm(forms.Form):
    """
    Form for creating and editing a course run.

    Fields:
        title: Free-text run identifier
        semester: Semester in YYYY-(SS|WS) format (enforced unless status is Demo)
        study_program: Select from BIF, BWI
        course_level: Select from PRO-1, PRO-2
        instructor: User select (staff users + course instructors)
        status: Active, Completed, or Demo
        start_date: Date
        end_date: Date
        weeks: Integer, default 12
        excluded_weeks: List of week numbers to exclude
        test_date_count: Integer, default 6
    """

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 2026-WS_BIF_PRO-1"}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "—"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "—"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=get_user_model().objects.none(),
        required=False,
        empty_label="—",
        to_field_name="username",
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
        label="Weeks", initial=12, min_value=1
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        widget=forms.TextInput(attrs={"placeholder": "Comma-separated week numbers"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count", initial=6, min_value=1
    )

    def __init__(self, *args, **kwargs):
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        
        if self.course:
            # Build instructor queryset: staff users + course instructors
            User = get_user_model()
            instructor_ids = set(
                User.objects.filter(is_staff=True).values_list("id", flat=True)
            )
            course_instructor_ids = set(
                User.objects.filter(
                    course_users__course=self.course,
                    course_users__is_instructor=True,
                ).values_list("id", flat=True)
            )
            all_instructor_ids = instructor_ids | course_instructor_ids
            self.fields["instructor"].queryset = User.objects.filter(
                id__in=all_instructor_ids
            ).distinct().order_by("username")

    def clean_semester(self) -> str | None:
        """
        Validate semester format.

        The pattern YYYY-(SS|WS) is enforced for non-Demo runs.
        Demo runs may have any semester value or none at all.
        """
        semester = self.cleaned_data.get("semester", "")
        status = self.cleaned_data.get("status", "active")

        if not semester:
            return None

        # Only enforce format for non-Demo runs
        if status != "demo":
            if not self.SEMESTER_PATTERN.match(semester):
                raise forms.ValidationError(
                    "Semester must look like 2026-WS or 2026-SS."
                )

        return semester if semester else None

    def clean_excluded_weeks(self) -> list[int]:
        """Parse excluded weeks from comma-separated string."""
        value = self.cleaned_data.get("excluded_weeks", "")
        if not value or not value.strip():
            return []
        try:
            return [int(w.strip()) for w in value.split(",") if w.strip()]
        except ValueError:
            raise forms.ValidationError("Excluded weeks must be integers.")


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
