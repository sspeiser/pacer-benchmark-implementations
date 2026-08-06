"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from typing import Any

from datetime import date

from django import forms
from .models import CourseRun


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
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "excluded_weeks": forms.TextInput(attrs={"placeholder": "e.g. 3,5"}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        # Set instructor queryset if course is provided
        if course:
            from accounts.models import User
            from .models import CourseUser
            
            staff_users = User.objects.filter(is_staff=True)
            course_instructors = CourseUser.objects.filter(
                course=course, is_instructor=True
            ).select_related("user").values_list("user_id", flat=True)
            
            # Combine both into a single queryset of User objects
            from django.db.models import Q
            self.fields["instructor"].queryset = User.objects.filter(
                Q(is_staff=True) | Q(id__in=list(course_instructors))
            ).order_by("username")

        # Use model choices for status, study_program and course_level automatically.
        # Only need to customize widget if we want specific HTML attributes.

    def clean_excluded_weeks(self) -> list[int]:
        value = self.cleaned_data.get("excluded_weeks")
        if not value:
            return []
        
        if isinstance(value, list):
            return value
            
        try:
            # Convert comma-separated string to list of ints
            return [int(x.strip()) for x in value.split(",") if x.strip()]
        except ValueError:
            raise forms.ValidationError("Excluded weeks must be a comma-separated list of integers.")

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")

        if status != "demo":
            if not semester or not re.match(r"^\d{4}-(SS|WS)$", str(semester)):
                self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")
        
        return cleaned_data
