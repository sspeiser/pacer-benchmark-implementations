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

if TYPE_CHECKING:
    pass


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

    Collects identity attributes (semester, study program, course level, instructor)
    and scheduling parameters for a course run.
    """

    SEMESTER_REGEX = re.compile(r"^\d{4}-(SS|WS)$")

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 2026-WS_BIF_PRO-1"}),
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "— select —"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select(),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "— select —"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select(),
    )
    instructor = forms.ChoiceField(
        label="Instructor",
        required=False,
        widget=forms.Select(attrs={}),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select(),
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
        max_value=52,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        widget=forms.TextInput(attrs={"placeholder": "e.g. 3,7 (comma-separated)"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        max_value=30,
    )

    def __init__(self, *args: Any, **kwargs: Any):
        # Pop course before passing to super().__init__
        self.course = kwargs.pop("course", None)
        self.instance = kwargs.pop("instance", None)

        from accounts.models import User
        from courses.models import CourseUser

        super().__init__(*args, **kwargs)

        if self.course:
            # Get all staff users + course instructors
            candidate_ids: set[int] = set()
            # Staff users
            candidate_ids.update(
                User.objects.filter(is_staff=True).values_list("id", flat=True)
            )
            # Course instructors
            instructor_ids: list[int] = list(
                CourseUser.objects.filter(
                    course=self.course, is_instructor=True
                ).values_list("user_id", flat=True)
            )
            candidate_ids.update(instructor_ids)

            # Build options list - each option's text is the username
            users_qs = User.objects.filter(id__in=candidate_ids).order_by("username")
            field = self.fields["instructor"]
            choices: list[tuple[str, str]] = [("", "— select —")] + [
                (str(u.id), u.username) for u in users_qs
            ]
            field.__setattr__("choices", choices)

            # If editing an existing run, ensure the current instructor is available
            if self.instance and self.instance.instructor_id:
                current_instructor_id = str(self.instance.instructor_id)
                existing_choices = getattr(field, "choices", [])
                choice_list: list[tuple[str, str]] = [
                    tuple(c) for c in existing_choices
                ]
                # Check if current instructor is already in the list
                existing_ids = {str(c[0]) for c in choice_list}
                if current_instructor_id not in existing_ids:
                    # Add them at the end (maintaining sorted order would be nice but complex)
                    try:
                        user = User.objects.get(id=self.instance.instructor_id)
                        choice_list.append((current_instructor_id, user.username))
                    except User.DoesNotExist:
                        choice_list.append(
                            (current_instructor_id, "Unknown user (deleted)")
                        )
                field.__setattr__("choices", choice_list)

            # Initialize form data from instance if editing
            if self.instance and not self.data:
                self.fields["title"].initial = self.instance.title or ""
                self.fields["semester"].initial = self.instance.semester or ""
                self.fields["study_program"].initial = self.instance.study_program or ""
                self.fields["course_level"].initial = self.instance.course_level or ""
                self.fields["instructor"].initial = (
                    str(self.instance.instructor_id) if self.instance.instructor_id else ""
                )
                self.fields["status"].initial = self.instance.status or "active"
                if hasattr(self.instance, "start_date") and self.instance.start_date:
                    self.fields["start_date"].initial = (
                        self.instance.start_date.date()
                        if hasattr(self.instance.start_date, "date")
                        else self.instance.start_date
                    )
                if hasattr(self.instance, "end_date") and self.instance.end_date:
                    self.fields["end_date"].initial = (
                        self.instance.end_date.date()
                        if hasattr(self.instance.end_date, "date")
                        else self.instance.end_date
                    )
                self.fields["weeks"].initial = self.instance.weeks or 12
                self.fields["excluded_weeks"].initial = ",".join(
                    str(w) for w in (self.instance.excluded_weeks or [])
                )
                self.fields["test_date_count"].initial = self.instance.test_date_count or 6

    def clean_semester(self) -> str:
        """
        Basic semester validation.
        
        Cross-field validation with status (Demo exemption) is handled in clean().
        """
        semester: str = self.cleaned_data.get("semester") or ""
        # Empty semesters are valid (optional field)
        return semester

    def clean(self) -> dict[str, Any] | None:
        """
        Cross-field validation: Demo runs are exempt from semester format rule.
        """
        cleaned_data = super().clean()
        if not cleaned_data:
            return cleaned_data
        
        semester = cleaned_data.get("semester", "") or ""
        status = cleaned_data.get("status", "active") or "active"

        # If semester is empty, no format check needed
        if not semester:
            return cleaned_data

        # Demo runs are exempt from format validation
        if status == "demo":
            return cleaned_data

        # Validate format for non-Demo runs
        if not self.SEMESTER_REGEX.match(semester):
            self.add_error(
                "semester",
                forms.ValidationError("Semester must look like 2026-WS or 2026-SS."),
            )

        return cleaned_data

    def clean_excluded_weeks(self) -> str:
        """Parse excluded weeks string into a list of integers."""
        weeks_str: str = self.cleaned_data.get("excluded_weeks") or ""
        if not weeks_str.strip():
            return ""
        try:
            weeks = [int(w.strip()) for w in weeks_str.split(",") if w.strip()]
            # Validate all are integers
            _ = weeks  # Just parsing to validate, we use original string
            return weeks_str  # Return original string, we'll parse it on save
        except ValueError as err:
            raise forms.ValidationError(
                "Excluded weeks must be comma-separated integers."
            ) from err

    def get_excluded_weeks_list(self) -> list[int]:
        """Return the parsed excluded weeks as a list of integers."""
        if not self.cleaned_data:
            return []
        weeks_str: str = self.cleaned_data.get("excluded_weeks") or ""
        if not weeks_str.strip():
            return []
        try:
            return [int(w.strip()) for w in weeks_str.split(",") if w.strip()]
        except ValueError:
            return []
