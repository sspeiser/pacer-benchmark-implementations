"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from accounts.models import User
from django import forms
from django.utils.translation import gettext_lazy as _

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


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Validates semester format (unless status is Demo).
    The instructor field offers staff users and course instructors.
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
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"value": 12}),
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(attrs={"value": 6}),
        }

    # The course is fixed by the view, not a form field
    course = None  # type: Course | None

    def __init__(self, *args, **kwargs):
        """Set up instructor choices based on course context."""
        self.course = kwargs.pop("course", None)
        
        super().__init__(*args, **kwargs)

        if self.course:
            self._setup_instructor_choices()
        
        # On create form (no PK), set widget defaults that persist on submit
        if not self.instance.pk:
            # For status, the option with value 'active' will be selected by default
            # because Model uses default='active'. Just ensure weeks and counts have values.
            self.fields['weeks'].widget.attrs['value'] = 12
            self.fields['test_date_count'].widget.attrs['value'] = 6

    def _setup_instructor_choices(self) -> None:
        """
        Set instructor field choices to staff users + course instructors.

        The run's current instructor (if any) is always included.
        """
        if self.course is None:
            return

        # Staff users + course instructors
        user_ids = set()
        user_ids.update(
            User.objects.filter(is_staff=True).values_list("id", flat=True)
        )
        user_ids.update(
            CourseUser.objects.filter(
                course=self.course, is_instructor=True
            ).values_list("user_id", flat=True)
        )

        # If editing an existing run with an assigned instructor,
        # make sure they're included even if no longer staff/instructor
        if self.instance and self.instance.instructor_id:
            user_ids.add(self.instance.instructor_id)

        users = User.objects.filter(id__in=user_ids).order_by("username")
        
        # Build choices as (value, label) tuples
        choices = [(u.id, u.username) for u in users]

        # Set the field's choices
        self.fields["instructor"].choices = [""] + choices

    def clean(self) -> dict:
        """
        Validate semester format (unless status is Demo).
        """
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "")
        status = cleaned_data.get("status", CourseRun.Status.ACTIVE)

        # Semiester validation: enforce format unless status is Demo
        if semester and status != CourseRun.Status.DEMO:
            pattern = r"^\d{4}-(SS|WS)$"
            if not re.match(pattern, semester):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )

        return cleaned_data
