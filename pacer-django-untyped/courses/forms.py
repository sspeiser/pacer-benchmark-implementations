"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re
from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import CourseRun, TestDate


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing CourseRun instances.
    
    Validates semester format unless course run title contains 'Demo'.
    Semester must match pattern like 'WS 2025/26' or 'SS 2025/26'.
    """

    class Meta:
        model = CourseRun
        fields = [
            'title', 'start_date', 'end_date', 'semester',
            'study_program', 'course_level', 'instructor', 'status'
        ]
        widgets = {
            'title': forms.TextInput(attrs={'class': 'input'}),
            'start_date': forms.DateInput(attrs={'type': 'date', 'class': 'input'}),
            'end_date': forms.DateInput(attrs={'type': 'date', 'class': 'input'}),
            'semester': forms.TextInput(attrs={'class': 'input', 'placeholder': 'e.g., WS 2025/26'}),
            'study_program': forms.TextInput(attrs={'class': 'input'}),
            'course_level': forms.Select(attrs={'class': 'select'}),
            'instructor': forms.TextInput(attrs={'class': 'input'}),
            'status': forms.Select(attrs={'class': 'select'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get('start_date')
        end_date = cleaned_data.get('end_date')
        semester = cleaned_data.get('semester')
        title = cleaned_data.get('title', '')

        # Validate date relationship: end_date must be after start_date
        if start_date and end_date:
            if end_date <= start_date:
                raise forms.ValidationError(
                    'End date must be after start date.'
                )

        # Validate semester format unless title contains 'demo' (case-insensitive)
        if semester and 'demo' not in title.lower():
            # Accept formats like "WS 2025/26", "SS 2025/26", "WiSe 2025/26", "SoSe 2025/26"
            semester_pattern = re.compile(
                r'^(WS|SS|WiSe|SoSe|Winter|Summer|winter|summer)\\s+\d{4}/\d{2,4}$'
            )
            if not semester_pattern.match(semester):
                self.add_error(
                    'semester',
                    'Semester must follow format "WS 2025/26" or similar. '
                    '(Demo runs are exempt from this validation.)'
                )

        return cleaned_data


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
