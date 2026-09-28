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

from .models import CourseRun

if TYPE_CHECKING:
    from accounts.models import User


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


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields match the spec's form control contract exactly.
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
            "title": forms.TextInput(attrs={"class": "input"}),
            "semester": forms.TextInput(attrs={"class": "input"}),
            "start_date": forms.DateInput(attrs={"type": "date", "class": "input"}),
            "end_date": forms.DateInput(attrs={"type": "date", "class": "input"}),
            "weeks": forms.NumberInput(attrs={"min": 1, "class": "input"}),
            "test_date_count": forms.NumberInput(attrs={"min": 0, "class": "input"}),
        }

    def __init__(self, *args: Any, **kwargs: Any):
        # Pop course from kwargs so it's available for instructor candidates
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        # Build instructor choices: staff users + course instructors
        if self.course:
            self.fields["instructor"].queryset = self._get_instructor_candidates()

    def _get_instructor_candidates(self) -> Any:
        """
        Get candidate users for the instructor select.

        Returns every staff user plus every instructor of the course.
        """
        User = get_user_model()
        from .models import CourseUser

        # Staff users
        staff_users = User.objects.filter(is_staff=True)

        # Course instructors (users who are instructors for this course)
        course_instructors = User.objects.filter(
            course_users__course=self.course,
            course_users__is_instructor=True,
        )

        # Union of both sets
        candidates = User.objects.filter(
            id__in=list(staff_users.values_list("id", flat=True))
            + list(course_instructors.values_list("id", flat=True))
        ).distinct()

        # If current run already has an instructor assigned, ensure they're in the list
        if self.instance and self.instance.instructor_id:
            candidates = candidates.filter(
                id__in=list(candidates.values_list("id", flat=True))
                + [self.instance.instructor_id]
            ).distinct()

        return candidates.order_by("username")

    def clean_semester(self) -> str | None:
        """
        Validate semester format unless status is Demo.

        Format must match YYYY-(SS|WS), e.g. '2026-WS'.
        Demo runs are exempt from this validation (Requirement 7).
        """
        semester = self.cleaned_data.get("semester")
        status = self.cleaned_data.get("status", self.initial.get("status"))

        # If semester is empty/None, that's fine — it just shows as Needs review
        if not semester:
            return None

        # Demo runs are exempt from format validation
        if status == CourseRun.Status.DEMO:
            return semester

        # Validate format for non-Demo runs
        if not SEMESTER_RE.match(semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        return semester
