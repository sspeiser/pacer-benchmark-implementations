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
from django.db.models import QuerySet

User = get_user_model()


class CourseRunForm(forms.Form):
    """
    Form for creating or editing a course run.

    Fields:
        title: Free-text title for the run
        semester: Semester in format YYYY-SS or YYYY-WS (e.g., 2026-WS)
        study_program: Select from BIF, BWI
        course_level: Select from PRO-1, PRO-2
        instructor: Select from staff users + course instructors
        status: Select from active, completed, demo
        start_date: Date field for run start
        end_date: Date field for run end
        weeks: Integer for number of weeks
        excluded_weeks: Integer list for excluded weeks
        test_date_count: Integer for number of test dates
    """

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"class": "input"}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=10,
        required=False,
        widget=forms.TextInput(attrs={"class": "input", "placeholder": "e.g., 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "---"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select(attrs={"class": "select"}),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "---"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select(attrs={"class": "select"}),
    )
    instructor = forms.IntegerField(
        label="Instructor",
        required=False,
        widget=forms.Select(attrs={"class": "select"}),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select(attrs={"class": "select"}),
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date", "class": "input"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date", "class": "input"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        min_value=1,
        max_value=52,
        widget=forms.NumberInput(attrs={"class": "input", "min": 1, "max": 52}),
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        help_text="Comma-separated week numbers (e.g., 5,6)",
        widget=forms.TextInput(attrs={"class": "input", "placeholder": "e.g., 5,6"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        max_value=30,
        widget=forms.NumberInput(attrs={"class": "input", "min": 0, "max": 30}),
    )

    SEMESTER_REGEX = re.compile(r"^\d{4}-(SS|WS)$")

    def __init__(self, *args, **kwargs):
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        self._populate_instructor_choices()

    def _populate_instructor_choices(self):
        """
        Populate instructor choices with staff users + course instructors.
        Per Requirement 6: candidates are every staff user of the application
        together with every instructor of the course.
        """
        if not self.course:
            return

        # Get all staff users
        staff_users = User.objects.filter(is_staff=True).order_by("username")

        # Get all course instructors
        from .models import CourseUser

        course_instructors = (
            User.objects.filter(
                course_users__course=self.course,
                course_users__is_instructor=True,
            )
            .distinct()
            .order_by("username")
        )

        # Combine: staff users + course instructors (union)
        candidate_ids = set(staff_users.values_list("id", flat=True))
        candidate_ids.update(course_instructors.values_list("id", flat=True))

        candidates = User.objects.filter(id__in=candidate_ids).order_by("username")

        self.fields["instructor"].widget.choices = [("", "---*")] + [
            (user.id, user.username) for user in candidates
        ]

    def clean_semester(self) -> str:
        """
        Basic semester validation — format check is done in clean().
        """
        return self.cleaned_data.get("semester", "")

    def clean_excluded_weeks(self) -> list[int]:
        """Parse excluded_weeks from comma-separated string to list of ints."""
        raw = self.cleaned_data.get("excluded_weeks", "")
        if not raw or not raw.strip():
            return []
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        try:
            return [int(p) for p in parts]
        except ValueError:
            raise forms.ValidationError("Excluded weeks must be comma-separated integers.")

    def clean(self) -> dict[str, object]:
        """
        Cross-field validation: end_date must be after start_date.
        Semester format validation unless status is Demo.
        """
        cleaned = super().clean()

        # End date after start date
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if start and end and end <= start:
            raise forms.ValidationError(
                "End date must be after start date."
            )

        # Semester format validation (except for Demo runs)
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", "active")

        if semester and not self.SEMESTER_REGEX.match(semester):
            if status != "demo":
                raise forms.ValidationError(
                    "Semester must look like 2026-WS or 2026-SS."
                )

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
