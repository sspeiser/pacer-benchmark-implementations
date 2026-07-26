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

if TYPE_CHECKING:
    from .models import Course, CourseRun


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
    Form for creating and editing course runs.

    Validates semester format unless status is Demo.
    Instructor candidates are staff users + course instructors.
    """

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
    SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."

    title = forms.CharField(
        label="Title",
        max_length=255,
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        max_length=10,
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "---"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "---"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.ChoiceField(
        label="Instructor",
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
        label="Weeks", initial=12, min_value=1
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks (comma-separated)",
        required=False,
        initial="",
    )
    test_date_count = forms.IntegerField(
        label="Test date count", initial=6, min_value=0
    )

    def __init__(
        self,
        *args: any,
        course: Course | None = None,
        instance: CourseRun | None = None,
        **kwargs: any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.course = course
        self.instance = instance

        # Build instructor candidates: staff users + course instructors
        if course is not None:
            user_model = get_user_model()
            candidates = user_model.objects.filter(is_staff=True).distinct()
            # Add course instructors who may not have staff role
            instructor_ids = (
                course.course_users.filter(is_instructor=True)
                .values_list("user_id", flat=True)
            )
            candidate_ids = set(candidates.values_list("id", flat=True)) | set(
                instructor_ids
            )
            candidates = user_model.objects.filter(id__in=candidate_ids).order_by("username")

            # If editing and current instructor not in list, add them
            if (
                instance is not None
                and instance.instructor_id is not None
                and instance.instructor_id not in candidate_ids
            ):
                candidates = candidates.union(
                    user_model.objects.filter(id=instance.instructor_id)
                ).order_by("username")

            self.fields["instructor"].choices = [
                ("", "-- None --")] + [(str(u.id), u.username) for u in candidates]

        # Pre-fill from instance
        if instance is not None:
            self.fields["title"].initial = instance.title
            self.fields["semester"].initial = instance.semester or ""
            self.fields["study_program"].initial = instance.study_program or ""
            self.fields["course_level"].initial = instance.course_level or ""
            self.fields["instructor"].initial = (
                str(instance.instructor_id) if instance.instructor_id else ""
            )
            self.fields["status"].initial = instance.status
            self.fields["start_date"].initial = instance.start_date
            self.fields["end_date"].initial = instance.end_date
            self.fields["weeks"].initial = instance.weeks
            self.fields["excluded_weeks"].initial = ", ".join(
                str(w) for w in (instance.excluded_weeks or [])
            )
            self.fields["test_date_count"].initial = instance.test_date_count

    def clean(self) -> dict[str, any]:
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "").strip()
        status = cleaned_data.get("status", "active")

        # Only validate semester format for non-Demo runs
        if semester and status != "demo" and not self.SEMESTER_PATTERN.match(semester):
            self.add_error("semester", self.SEMESTER_ERROR)

        return cleaned_data
