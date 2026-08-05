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


class CreateCourseRunForm(forms.Form):
    """Form for creating a new course run via the instructor dashboard."""
    
    title = forms.CharField(
        label="Title", max_length=255,
        help_text='e.g., "Spring 2026" or follow convention "<semester>_<study program>_<course level>"'
    )
    semester = forms.CharField(
        label="Semester (YYYY-QX): e.g. 2024-WS", max_length=10, widget=forms.TextInput(attrs={'type': 'text'}), required=True
    )
    
    study_program = forms.ChoiceField(label="Study Program", choices=[("BIF", "Bachelor of Information Processing"), ("BWI", "Bachelor with International focus")], initial=None)  # Will be validated by custom cleaning
    
    course_level = forms.ChoiceField(
        label="Course Level", 
        choices=[("PRO-1", "Programming I"), ("PRO-2", "Programming II")]
    )
    
    instructor = forms.ChoiceField(label='Instructor', widget=forms.Select(attrs={'aria-required': 'true'}))  # Will be populated via custom method
    
    status = forms.ChoiceField(      
        label="Status",       
        choices=[("active", ""), ("completed", "Completed"), ("demo", "")],
    )

FORM_EOF && echo "Form added, checking lines"
