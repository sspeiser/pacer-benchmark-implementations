"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from django import forms

from .models import Course, CourseRun, CourseUser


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


class CourseRunForm(forms.Form):
    """
    Form for creating and editing a course run.

    Exposes fields matching the spec's control contract.
    The course is fixed by the URL context and is not a form field.
    """

    semester_pattern = re.compile(r"^\d{4}-(SS|WS)$")

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=9,
        required=False,
        widget=forms.TextInput(),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "---------"), *CourseRun.StudyProgram.choices],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "---------"), *CourseRun.CourseLevel.choices],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=None,  # Set by caller via __init__
        required=False,
        empty_label="---------",
    )
    status = forms.ChoiceField(
        label="Status",
        choices=CourseRun.RunStatus.choices,
        initial=CourseRun.RunStatus.ACTIVE,
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        min_value=1,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        help_text="Comma-separated week numbers (e.g., 3,5,7)",
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
    )

    def __init__(
        self,
        data: dict | None = None,
        files: any | None = None,
        course: Course | None = None,
        instance: CourseRun | None = None,
        **kwargs: any,
    ) -> None:
        super().__init__(data, files, **kwargs)

        # Build instructor candidates: staff users + course instructors
        from accounts.models import User

        instructor_ids: list[int] = []

        # Staff users
        instructor_ids.extend(
            User.objects.filter(is_staff=True).values_list("id", flat=True)
        )

        # Course instructors (may not have staff role)
        if course:
            instructor_ids.extend(
                CourseUser.objects.filter(
                    course=course, is_instructor=True
                ).values_list("user_id", flat=True)
            )

        # Build queryset from collected IDs
        instructor_qs = User.objects.filter(id__in=set(instructor_ids)).order_by(
            "username"
        )

        # Ensure the current run's assigned instructor is always an option
        if instance and instance.instructor_id:
            instructor_qs = (
                instructor_qs | User.objects.filter(pk=instance.instructor_id)
            ).distinct().order_by("username")

        self.fields["instructor"].queryset = instructor_qs

    def clean_semester(self) -> str:
        """Validate semester format (YYYY-SS or YYYY-WS), exempted for Demo."""
        semester = self.cleaned_data.get("semester", "")

        # Read status from raw data since it's defined after semester in the
        # field order and won't be in cleaned_data yet when this runs.
        raw_status = getattr(self, "data", None)
        if raw_status:
            raw_status = raw_status.get("status", "active")
        else:
            raw_status = self.initial.get("status", "active")

        # Demo runs are exempt from the format rule
        if raw_status == CourseRun.RunStatus.DEMO:
            return semester

        # Empty semester is allowed (shows Needs review)
        if not semester:
            return semester

        if not self.semester_pattern.match(semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        return semester
