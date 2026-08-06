"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date, time

from django import forms
from django.contrib.auth import get_user_model

User = get_user_model()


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


# Import inline to avoid circular imports
from courses.models import CourseRun  # noqa: E402

SEMESTER_PATTERN = re.compile(r'^\d{4}-(SS|WS)$')


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run.

    Validates semester format (YYYY-SS or YYYY-WS) unless status is Demo,
    in which case any semester is allowed including blank.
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
        ]
        widgets = {
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
            'title': forms.TextInput(),
            'semester': forms.TextInput(),
            'study_program': forms.Select(),
            'course_level': forms.Select(),
            'instructor': forms.Select(),
            'status': forms.Select(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Build instructor choices: all staff users + course instructors
        if course is not None:
            staff_qs = User.objects.filter(is_staff=True).values('id')
            course_instructor_ids = (
                get_user_model().objects.filter(
                    course_users__course=course,
                    course_users__is_instructor=True,
                ).distinct().values_list('id', flat=True)
            )
            # Combine using __in with union-like behavior via ID set
            instructor_ids = list(set(staff_qs.values_list('id', flat=True)) | set(course_instructor_ids))
            
            self.fields['instructor'].queryset = User.objects.filter(id__in=instructor_ids).order_by('username')
        else:
            self.fields['instructor'].queryset = User.objects.filter(is_staff=True).order_by('username')

        # Make first option blank (empty string is valid since it means None for FK)
        self.fields['instructor'].empty_label = '--'

    def clean_semester(self):
        """Validate semester format (YYYY-SS or YYYY-WS), except when status is Demo."""
        value = str(self.cleaned_data.get('semester', '')).strip()
        # Check raw data for status since it might not be validated yet
        # (field validation order depends on definition order)
        status = str(self.data.get('status', '')).lower() if hasattr(self, 'data') else ''

        # Demo status exempts from semester format rule
        if status == 'demo':
            return value
        if not value:
            # Empty semester is allowed (it means "Needs review")
            return value
        if len(value) != 7:
            raise forms.ValidationError(
                'Semester must look like 2026-WS or 2026-SS.'
            )
        if not SEMESTER_PATTERN.match(value):
            raise forms.ValidationError(
                'Semester must look like 2026-WS or 2026-SS.'
            )
        return value

    def clean_status(self):
        """Make sure we get a valid status value."""
        return str(self.cleaned_data.get('status', 'active'))
