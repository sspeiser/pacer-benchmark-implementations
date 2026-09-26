"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model

from .models import Course, CourseRun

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


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Enforces exact HTML name attributes per specification contracts.
    Validates semester format (YYYY-SS or YYYY-WS) unless status is 'demo'.
    Instructor dropdown includes all staff users + course instructors.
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
            "test_date_count",
            "enrollment_open",
            "excluded_weeks",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={"class": "input", "placeholder": "e.g. Spring 2025"}
            ),
            "semester": forms.TextInput(
                attrs={"class": "input", "placeholder": "e.g. 2025-SS or 2025-WS"}
            ),
            "study_program": forms.Select(attrs={"class": "select"}),
            "course_level": forms.Select(attrs={"class": "select"}),
            "instructor": forms.Select(attrs={"class": "select"}),
            "status": forms.Select(attrs={"class": "select"}),
            "start_date": forms.DateInput(
                attrs={"class": "input", "type": "date"}
            ),
            "end_date": forms.DateInput(
                attrs={"class": "input", "type": "date"}
            ),
            "weeks": forms.NumberInput(attrs={"class": "input", "min": 1}),
            "test_date_count": forms.NumberInput(
                attrs={"class": "input", "min": 1}
            ),
            "enrollment_open": forms.CheckboxInput(attrs={"class": "checkbox"}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        # Build instructor queryset: all staff users + course instructors
        base_instructors = User.objects.filter(is_staff=True).distinct()
        if course:
            course_instructors = (
                User.objects.filter(
                    courseuser__course=course, courseuser__is_instructor=True
                )
            )
            qs = base_instructors | course_instructors
        else:
            qs = base_instructors
        self.fields["instructor"].queryset = qs.order_by("username")

    def clean_semester(self):
        """
        Validate semester format: YYYY-(SS|WS).

        Skipped when status is 'demo' (Demo courses have no formal semester).
        """
        semester = self.cleaned_data.get("semester")
        status = self.cleaned_data.get("status")

        # Skip validation if empty or demo status
        if not semester:
            return semester
        if status == CourseRun.Status.DEMO:
            return semester

        # Validates format: 4-digit year followed by dash and SS or WS
        pattern = r"^\d{4}-(SS|WS)$"
        if not re.match(pattern, semester):
            raise forms.ValidationError(
                "Invalid semester format. Must be YYYY-SS or YYYY-WS (e.g., 2025-SS)."
            )

        return semester

    def clean(self):
        """
        Cross-field validation: end_date must be >= start_date.
        """
        cleaned_data = super().clean()
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")

        if start_date and end_date and end_date < start_date:
            raise forms.ValidationError(
                "End date must be on or after the start date."
            )

        return cleaned_data
