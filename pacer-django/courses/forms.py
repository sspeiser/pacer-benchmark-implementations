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

from .models import CourseRun

User = get_user_model()

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields:
        title: Free-text run identifier
        semester: Semester in format YYYY-SS or YYYY-WS (unless Demo)
        study_program: BIF or BWI
        course_level: PRO-1 or PRO-2
        instructor: Staff user or course instructor
        status: Active, Completed, or Demo
        start_date: When the run starts
        end_date: When the run ends
        weeks: Number of weeks (default 12)
        excluded_weeks: Weeks to skip
        test_date_count: Number of test dates (default 6)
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
            "title": forms.TextInput(attrs={"maxlength": 255}),
            "semester": forms.TextInput,
            "study_program": forms.Select,
            "course_level": forms.Select,
            "instructor": forms.Select,
            "status": forms.Select,
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"min": 1, "max": 52}),
            "test_date_count": forms.NumberInput(attrs={"min": 1, "max": 30}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        if course:
            # Build instructor choices: staff users + course instructors
            staff_users = User.objects.filter(is_staff=True).order_by("username")
            course_instructors = User.objects.filter(
                course_users__course=course,
                course_users__is_instructor=True,
            ).order_by("username")

            # Combine and deduplicate, preserving the current instructor if editing
            all_instructors = list(staff_users)
            existing_ids = {u.id for u in all_instructors}
            for ci in course_instructors:
                if ci.id not in existing_ids:
                    all_instructors.append(ci)
                    existing_ids.add(ci.id)

            # If editing, ensure current instructor is always an option
            if self.instance and self.instance.id and self.instance.instructor:
                current_instr = self.instance.instructor
                if current_instr.id not in existing_ids:
                    all_instructors.append(current_instr)
                    existing_ids.add(current_instr.id)

            self.fields["instructor"].choices = [
                (u.id, u.username) for u in all_instructors
            ]

        # Default values for new runs
        if not self.instance.pk:
            self.fields["status"].initial = "active"
            self.fields["weeks"].initial = 12
            self.fields["test_date_count"].initial = 6

    def clean_semester(self):
        """
        Validate semester format unless status is Demo.

        For non-Demo runs, semester must match YYYY-SS or YYYY-WS.
        For Demo runs, any value (or empty) is accepted.
        """
        status = self.cleaned_data.get("status")
        semester = self.cleaned_data.get("semester", "").strip()

        if semester:  # Only validate if a value was entered
            if status != "demo":
                if not SEMESTER_RE.match(semester):
                    raise forms.ValidationError(
                        "Semester must look like 2026-WS or 2026-SS."
                    )
        return semester

    def clean_excluded_weeks(self):
        """Handle excluded weeks from form data."""
        raw = self.cleaned_data.get("excluded_weeks")
        if raw is None:
            return []
        if isinstance(raw, list):
            return [int(w) for w in raw if w]
        # If it comes as a string (e.g. comma-separated), parse it
        try:
            import json
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return []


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
