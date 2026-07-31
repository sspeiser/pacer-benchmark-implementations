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
from django.db.models import Q

if TYPE_CHECKING:
    from .models import Course, CourseRun


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunModelChoices:
    """Mirror the model choices so the form can reference them without a circular import."""

    STUDY_PROGRAMS = [
        ("BIF", "BIF"),
        ("BWI", "BWI"),
    ]

    COURSE_LEVELS = [
        ("PRO-1", "PRO-1"),
        ("PRO-2", "PRO-2"),
    ]

    STATUS_CHOICES = [
        ("active", "Active"),
        ("completed", "Completed"),
        ("demo", "Demo"),
    ]


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.

    Includes identity attributes (semester, study program, course level,
    instructor) and status alongside the scheduling fields.
    """

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"maxlength": "255"}),
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "---")] + CourseRunModelChoices.STUDY_PROGRAMS,
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "---")] + CourseRunModelChoices.COURSE_LEVELS,
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=None,  # Set by __init__ based on course
        required=False,
        empty_label="---",
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("", "---")] + CourseRunModelChoices.STATUS_CHOICES,
        initial="active",
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args: object, **kwargs: object) -> None:
        course = kwargs.pop("course", None)
        instance = kwargs.pop("instance", None)
        super().__init__(*args, **kwargs)
        from .models import CourseUser

        self.course = course
        self.instance = instance
        # Instructor candidates: all staff users + course instructors
        User = get_user_model()
        course_instructor_ids = set(
            CourseUser.objects.filter(
                course=course, is_instructor=True
            ).values_list("user_id", flat=True)
        )
        self.fields["instructor"].queryset = User.objects.filter(
            Q(is_staff=True) | Q(id__in=course_instructor_ids)
        ).order_by("username")

        # If we have an instance, ensure current instructor is in the queryset
        if instance is not None and hasattr(instance, "instructor") and instance.instructor_id:
            current_id = instance.instructor_id
            qs = self.fields["instructor"].queryset
            if not qs.filter(id=current_id).exists():
                qs = qs | User.objects.filter(id=current_id)
                self.fields["instructor"].queryset = qs

        # Pre-populate from instance
        if instance is not None:
            for field_name in ("title", "semester", "study_program", "course_level",
                               "status", "start_date", "end_date"):
                if hasattr(instance, field_name):
                    val = getattr(instance, field_name)
                    if val is not None and val != "":
                        self.fields[field_name].initial = val
            if hasattr(instance, "instructor") and instance.instructor_id:
                self.fields["instructor"].initial = instance.instructor_id

    def clean_semester(self) -> str:
        """Validate semester format. Demo status exemption checked in clean()."""
        return self.cleaned_data.get("semester", "") or ""

    def clean(self) -> dict[str, object]:
        cleaned = super().clean()
        # Validate semester format with status-aware check
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", "active")
        if status != "demo" and semester and not SEMESTER_PATTERN.match(semester):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")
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
