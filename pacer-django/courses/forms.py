"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date

from django import forms
import django.db.models as models
from django.db.models import Q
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
    Form for creating/editing course runs.

    Fields per spec:
    - Title (text)
    - Semester (text, format YYYY-SS or YYYY-WS, except Demo status)
    - Study program (select BIF/BWI)
    - Course level (select PRO-1/PRO-2)
    - Instructor (select user with staff or course instructor role)
    - Status (select Active/Completed/Demo)
    - Start date, End date, Weeks, Excluded weeks, Test date count
    """

    class Meta:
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
        # Get course from kwargs (passed by view)
        self.course = kwargs.pop('course', None)
        super().__init__(*args, **kwargs)

        if self.course:
            # Instructor field: staff users + course instructors
            from accounts.models import User
            from .models import CourseUser
            
            # Get all instructors for this course
            course_instructor_ids = CourseUser.objects.filter(
                course=self.course, is_instructor=True
            ).values_list('user_id', flat=True)
            
            # Get all staff users plus course instructors
            self.fields['instructor'].queryset = User.objects.filter(
                models.Q(is_staff=True) | models.Q(id__in=course_instructor_ids)
            )

    def clean_semester(self):
        """Validate semester format: YYYY-SS or YYYY-WS."""
        import re
        from django.core.exceptions import ValidationError
        
        semester = self.cleaned_data.get('semester')
        status = self.cleaned_data.get('status', 'active')
        
        # Demo runs are exempt from format validation (spec R14)
        if status == 'demo':
            return semester
        
        if not semester:
            raise ValidationError("Semester is required for non-Demo runs.")
        
        pattern = r'^\d{4}-(SS|WS)$'
        if not re.match(pattern, semester):
            raise ValidationError('Semester must look like 2026-WS or 2026-SS.')
        
        return semester


class TestDateGenerationForm(forms.Form):
    """
    Form for generating test dates.

    Fields per spec:
    - First date (date)
    - First time (time)
    - Interval weeks (integer)
    - Number of tests (integer)
    """
    first_date = forms.DateField(
        label="First date", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="First time", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval in weeks between tests", min_value=1, max_value=30
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates to generate", min_value=1, max_value=30
    )
