"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



from datetime import time as dt_time

import re
from django import forms

from .models import CourseRun, TestDate


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Validates semester format unless the run is a demo run.
    Attributes:
        name: Short slug identifier (e.g., "spring-2026")
        title: Display title shown on the list view
        semester: Human-readable semester (validated as <Season> YYYY)
        start_date, end_date: Date range of the run
        weeks: Number of calendar weeks
        excluded_weeks: JSON array of week numbers to skip
        status: Planning / Active / Completed / Archived
        enrollment_open: Whether participants may enroll
    """

    class Meta:
        model = CourseRun
        fields = [
            'name',
            'title',
            'semester',
            'start_date',
            'end_date',
            'weeks',
            'excluded_weeks',
            'status',
            'enrollment_open',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'semester': forms.TextInput(attrs={'class': 'form-control'}),
            'start_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'end_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'weeks': forms.NumberInput(attrs={'min': 1, 'max': 100, 'class': 'form-control'}),
            'excluded_weeks': forms.Textarea(attrs={
                'rows': 2,
                'placeholder': 'e.g. [3, 7]',
                'class': 'form-control',
            }),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'enrollment_open': forms.CheckboxInput(),
        }

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get('excluded_weeks')
        if not raw:
            return []
        try:
            import json
            data = json.loads(raw)
            if not isinstance(data, list):
                raise ValueError('Excluded weeks must be a JSON array.')
            return [int(w) for w in data]
        except (ValueError, TypeError) as exc:
            raise forms.ValidationError(f'Invalid JSON: {exc}')

    def clean_semester(self):
        semester = self.cleaned_data.get('semester')
        name = self.cleaned_data.get('name', '')
        # Demo runs bypass semester format validation
        if name and str(name).lower().startswith('demo'):
            return semester
        if not semester:
            return semester
        pattern = re.compile(r'^[A-Za-z]+\s+\d{4}$')
        if not pattern.match(semester):
            raise forms.ValidationError(
                'Semester must follow the format "<Season> YYYY" (e.g., Spring 2026).'
            )
        return semester


class TestDateForm(forms.ModelForm):
    """Form for creating and editing individual test dates."""

    class Meta:
        model = TestDate
        fields = ['scheduled_at', 'registration_deadline']
        widgets = {
            'scheduled_at': forms.DateTimeInput(attrs={'type': 'datetime-local', 'class': 'form-control'}),
            'registration_deadline': forms.DateTimeInput(attrs={'type': 'datetime-local', 'class': 'form-control'}),
        }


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
