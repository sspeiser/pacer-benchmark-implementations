"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date

from django import forms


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

    Fields include identity attributes (semester, study_program, course_level, instructor)
    and scheduling parameters.
    """

    class Meta:
        from .models import CourseRun
        model = CourseRun
        fields = [
            'title',
            'semester',
            'study_program',
            'course_level',
            'instructor',
            'status',
            'start_date',
            'end_date',
            'weeks',
            'excluded_weeks',
            'test_date_count',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Make fields optional - missing values show "Needs review" in the list
        self.fields['semester'].required = False  # Demo runs can have empty semester
        self.fields['study_program'].required = False
        self.fields['course_level'].required = False
        self.fields['instructor'].required = False

    def clean(self):
        """Validate form fields that depend on other field values."""
        cleaned_data = super().clean()
        
        # Semester validation depends on status
        semester = cleaned_data.get('semester', '')
        status = cleaned_data.get('status', '')
        
        import re
        pattern = r'^\d{4}-(SS|WS)$'
        
        # Non-Demo runs require valid semester format (or empty for creation)
        if status != 'demo':
            if semester and not re.match(pattern, semester):
                self.add_error('semester', 'Semester must look like 2026-WS or 2026-SS.')
        
        return cleaned_data

    def clean_study_program(self):
        """Validate study program is one of the allowed values."""
        study_program = self.cleaned_data.get('study_program', '')
        if study_program and study_program not in ['BIF', 'BWI']:
            raise forms.ValidationError('Invalid study program.')
        return study_program

    def clean_course_level(self):
        """Validate course level is one of the allowed values."""
        course_level = self.cleaned_data.get('course_level', '')
        if course_level and course_level not in ['PRO-1', 'PRO-2']:
            raise forms.ValidationError('Invalid course level.')
        return course_level

    def clean_status(self):
        """Validate status is one of the allowed values."""
        from .models import CourseRun
        status = self.cleaned_data.get('status', '')
        if status and status not in [choice[0] for choice in CourseRun.CourseRunStatus.choices]:
            raise forms.ValidationError('Invalid status.')
        return status

