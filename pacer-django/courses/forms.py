"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import CourseRun, CourseUser


class CourseRunForm(forms.ModelForm):
    """Create or update the identity and scheduling details of a course run."""

    excluded_weeks = forms.CharField(required=False, help_text="Comma-separated week numbers")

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
        }

    def __init__(self, *args: object, course: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        user_model = get_user_model()
        instructor_ids = CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list("user_id", flat=True)
        self.fields["instructor"].queryset = user_model.objects.filter(
            Q(is_staff=True) | Q(id__in=instructor_ids)
        ).order_by("username")
        if self.instance.instructor_id:
            self.fields["instructor"].queryset = (
                self.fields["instructor"].queryset | user_model.objects.filter(id=self.instance.instructor_id)
            )
        if self.instance.excluded_weeks:
            self.initial["excluded_weeks"] = ", ".join(map(str, self.instance.excluded_weeks))

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")
        if semester and status != CourseRun.Status.DEMO:
            import re
            if not re.fullmatch(r"\d{4}-(SS|WS)", str(semester)):
                self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")
        return cleaned_data

    def clean_excluded_weeks(self) -> list[int]:
        value = self.cleaned_data["excluded_weeks"].strip()
        if not value:
            return []
        try:
            return [int(number.strip()) for number in value.split(",")]
        except ValueError as error:
            raise forms.ValidationError("Enter comma-separated week numbers.") from error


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
