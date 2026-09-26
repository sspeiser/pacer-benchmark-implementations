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

from .models import Course, CourseRun

User = get_user_model()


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

    Fields include title, semester, study program, course level,
    instructor, status, start/end dates, weeks, excluded weeks, and test date count.
    """

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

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
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"type": "number"}),
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(attrs={"type": "number"}),
        }

    def __init__(self, *args, **kwargs):
        # Pop course from kwargs if provided
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        if self.course:
            self._build_instructor_choices(self.course)

    def save(self, commit=True):
        """
        Save the form instance. Automatically sets the course from
        the form's `course` attribute.
        """
        run = super().save(commit=False)
        if self.course:
            run.course = self.course
        if commit:
            run.save()
        return run

    def _build_instructor_choices(self, course: Course) -> None:
        """
        Build instructor choices: all staff users + all course instructors.

        The run's currently assigned instructor (if any) is always included.
        Each option's visible text is the candidate's username.
        """
        # Get all staff users
        staff_users = User.objects.filter(is_staff=True).order_by("username")

        # Get all course instructors
        course_instructors = User.objects.filter(
            course_users__course=course,
            course_users__is_instructor=True,
        ).order_by("username")

        # Combine unique users (staff + course instructors)
        combined_ids = set(staff_users.values_list("id", flat=True)) | set(
            course_instructors.values_list("id", flat=True)
        )
        all_candidates = User.objects.filter(id__in=combined_ids).order_by("username")

        # If this is an edit form and the current instructor isn't in the list,
        # add them back
        if self.instance and self.instance.pk and self.instance.instructor_id:
            if self.instance.instructor_id not in combined_ids:
                combo_set = set(all_candidates.values_list("id", flat=True))
                combo_set.add(self.instance.instructor_id)
                all_candidates = User.objects.filter(id__in=combo_set).order_by("username")

        self.fields["instructor"].queryset = all_candidates
        # Make instructor not required (can be empty/unset)
        self.fields["instructor"].required = False
        self.fields["instructor"].empty_label = "--- Select instructor ---"

    def clean(self) -> dict:
        r"""
        Cross-field validation: semester format depends on status.

        For non-Demo runs, semester must match pattern ^\d{4}-(SS|WS)$.
        Demo runs are exempt from this validation.
        Empty semester is allowed (will show as Needs review).
        """
        cleaned_data = super().clean()

        # Handle excluded_weeks - ensure it's a list, not empty string
        excluded = cleaned_data.get("excluded_weeks")
        if not isinstance(excluded, list):
            cleaned_data["excluded_weeks"] = []

        semester = cleaned_data.get("semester", "")
        if isinstance(semester, str):
            semester = semester.strip()
        status = cleaned_data.get("status", "active")

        # Empty semester is OK — will show as Needs review
        if not semester:
            return cleaned_data

        # Demo runs are exempt from the format rule
        if status != "demo":
            if not self.SEMESTER_PATTERN.match(semester):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )

        return cleaned_data
