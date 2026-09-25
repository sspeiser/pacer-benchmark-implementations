"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from django import forms
from django.conf import settings

from .models import CourseRun, CourseUser


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields:
        title: Free-text identifier for the run
        semester: Semester code in YYYY-SS or YYYY-WS format (validated unless Demo)
        study_program: Study program code (BIF, BWI)
        course_level: Course level (PRO-1, PRO-2)
        instructor: Assigned instructor (staff users + course instructors)
        status: Run status (active, completed, demo)
        start_date: Start date of the run
        end_date: End date of the run
        weeks: Number of weeks in the run
        excluded_weeks: Weeks to skip
        test_date_count: Number of test dates
    """

    # Replace JSONField with text input for easier editing
    excluded_weeks_text = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'rows': 2, 'class': 'input', 
                                     'placeholder': 'e.g., 3,7 (comma-separated week numbers)'}),
        label='Excluded weeks',
    )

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
            'test_date_count',
        ]
        widgets = {
            'title': forms.TextInput(attrs={'class': 'input'}),
            'semester': forms.TextInput(attrs={'class': 'input'}),
            'study_program': forms.Select(attrs={'class': 'select'}),
            'course_level': forms.Select(attrs={'class': 'select'}),
            'instructor': forms.Select(attrs={'class': 'select'}),
            'status': forms.Select(attrs={'class': 'select'}),
            'start_date': forms.DateInput(attrs={'type': 'date', 'class': 'input'}),
            'end_date': forms.DateInput(attrs={'type': 'date', 'class': 'input'}),
            'weeks': forms.NumberInput(attrs={'class': 'input', 'min': '1', 'max': '52'}),
            'test_date_count': forms.NumberInput(
                attrs={'class': 'input', 'min': '0', 'max': '30'}
            ),
        }

    def __init__(self, *args, **kwargs):
        # Accept course and current_user from kwargs to populate instructor choices
        self.course = kwargs.pop('course', None)
        self.current_user_id = kwargs.pop('current_user_id', None)
        super().__init__(*args, **kwargs)

        # Populate excluded_weeks_text field with current value
        if self.instance and self.instance.pk:
            weeks = self.instance.excluded_weeks or []
            if weeks:
                self.initial['excluded_weeks_text'] = ','.join(str(w) for w in weeks)

        # Populate instructor choices: staff users + course instructors
        if self.course:
            self._populate_instructor_choices()

    def _populate_instructor_choices(self):
        """Set instructor field choices to staff users + course instructors.
        
        The currently assigned instructor is always included in the options,
        even if they no longer have staff role or course instructor status.
        """
        from accounts.models import User

        qs = User.objects.filter(is_staff=True)

        # Add course instructors
        course_instructors = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list('user_id', flat=True)
        qs = qs | User.objects.filter(id__in=course_instructors)

        # Include currently assigned instructor if any (even if they lost their role)
        if self.instance and self.instance.pk and self.instance.instructor_id:
            qs = qs | User.objects.filter(id=self.instance.instructor_id)

        qs = qs.distinct().order_by('username')
        self.fields['instructor'].queryset = qs

    def clean_semester(self):
        """Validate semester format unless status is Demo."""
        semester = self.cleaned_data.get('semester', '')
        
        # Validation happens in the form-level clean() method to ensure
        # status is available. See clean() below.
        return semester

    def clean(self):
        """Form-level validation including cross-field checks.
        
        Validates semester format based on status field value.
        Demo runs are exempt from semester format validation.
        """
        cleaned_data = super().clean()
        
        semester = cleaned_data.get('semester', '')
        status = cleaned_data.get('status', 'active')

        # If semester is empty, that's fine (optional field)
        if not semester:
            return cleaned_data

        # Demo runs are exempt from format validation
        if status == CourseRun.Status.DEMO:
            return cleaned_data

        # Validate format: YYYY-SS or YYYY-WS
        pattern = r'^\d{4}-(SS|WS)$'
        if not re.match(pattern, semester):
            self.add_error('semester', 'Semester must look like 2026-WS or 2026-SS.')

        return cleaned_data

    def clean_excluded_weeks_text(self):
        """Parse comma-separated week numbers."""
        value = self.cleaned_data.get('excluded_weeks_text', '')
        if not value.strip():
            return []
        
        try:
            weeks = [int(w.strip()) for w in value.split(',') if w.strip()]
            return weeks
        except ValueError:
            raise forms.ValidationError('Enter comma-separated week numbers (e.g., 3,7).')

    def save(self, commit=True):
        """Save the form, handling excluded_weeks conversion."""
        instance = super().save(commit=False)
        # Set excluded_weeks from text field
        instance.excluded_weeks = self.cleaned_data.get('excluded_weeks_text', []) or []
        if commit:
            instance.save()
        return instance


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
