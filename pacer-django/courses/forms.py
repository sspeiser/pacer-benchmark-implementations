"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django import forms
from courses.models import CourseRun


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.
    """

    semester = forms.CharField(
        label="Semester",
        required=False,
        widget=forms.TextInput(),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Set choices for select fields based on model's TextChoices
        if "study_program" in self.fields:
            self.fields["study_program"].widget = forms.Select(choices=CourseRun.StudyProgram.choices)
        if "course_level" in self.fields:
            self.fields["course_level"].widget = forms.Select(choices=CourseRun.CourseLevel.choices)
        if "status" in self.fields:
            self.fields["status"].widget = forms.Select(choices=CourseRun.RunStatus.choices)

        # Set instructor queryset: staff + course instructors
        if "instructor" in self.fields:
            course_id = kwargs.get("course_id")
            if course_id:
                from accounts.models import User
                from courses.models import CourseUser
                staff = User.objects.filter(is_staff=True)
                instructors = CourseUser.objects.filter(
                    course_id=course_id, is_instructor=True
                ).values_list("user_id", flat=True)
                self.fields["instructor"].queryset = User.objects.filter(
                    models.Q(is_staff=True) | models.Q(id__in=instructors)
                ).order_by("username")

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
            "status": forms.Select(),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
        }

    def clean(self) -> Any:
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")

        if status != CourseRun.RunStatus.DEMO and semester:
            import re
            if not re.match(r"^\d{4}-(SS|WS)$", semester):
                self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

        return cleaned_data


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.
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
