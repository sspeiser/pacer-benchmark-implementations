"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, CourseUser

User = get_user_model()


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        skip_date_1/2/3: Optional dates to skip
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

    def get_skip_dates(self):
        """
        Get all specified skip dates as a set.

        Returns:
            Set of dates to skip during test date generation
        """
        skip_dates = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """Form for creating and editing course runs."""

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
            "weeks": forms.NumberInput(),
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        if course:
            self._populate_instructor_choices()
        # Default values for empty form
        if not self.instance.pk:
            self.fields["weeks"].initial = 12
            self.fields["test_date_count"].initial = 6
            self.fields["excluded_weeks"].initial = []

    def _populate_instructor_choices(self):
        """Set instructor choices to staff users + course instructors."""
        if not self.course:
            return
        # Get staff users
        staff_ids = User.objects.filter(is_staff=True).values_list("id", flat=True)
        # Get course instructors
        instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)
        # Union of both sets
        candidate_ids = set(staff_ids) | set(instructor_ids)
        # If current instance has an instructor not in candidates, include them
        if self.instance.pk and self.instance.instructor_id:
            candidate_ids.add(self.instance.instructor_id)
        candidates = User.objects.filter(id__in=candidate_ids).order_by("username")
        self.fields["instructor"].queryset = candidates

    def clean_excluded_weeks(self):
        value = self.cleaned_data.get("excluded_weeks")
        if not value:
            return []
        if isinstance(value, str) and value.strip() == "":
            return []
        return value

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status", "active")
        # Only enforce semester format when status is not Demo
        if semester and status != "demo" and not SEMESTER_PATTERN.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )
        return cleaned_data

