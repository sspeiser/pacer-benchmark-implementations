"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re
import json
from django import forms
from django.core.exceptions import ValidationError
from .models import CourseRun


class CourseRunForm(forms.ModelForm):
    class Meta:
        model = CourseRun
        fields = ['title', 'semester', 'study_program', 'course_level', 'instructor',
                  'status', 'start_date', 'end_date', 'weeks', 'excluded_weeks',
                  'test_date_count']
        widgets = {
            'title': forms.TextInput(),
            'semester': forms.TextInput(),
            'study_program': forms.Select(),
            'course_level': forms.Select(),
            'instructor': forms.Select(),
            'status': forms.Select(),
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
            'weeks': forms.NumberInput(),
            'excluded_weeks': forms.Textarea(),
            'test_date_count': forms.NumberInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        # Make identity attributes optional
        self.fields['semester'].required = False
        self.fields['study_program'].required = False
        self.fields['course_level'].required = False
        self.fields['instructor'].required = False

        # Get all staff users and course instructors for the instructor field
        from django.contrib.auth import get_user_model
        User = get_user_model()

        staff_users = User.objects.filter(is_staff=True)
        if course:
            from .models import CourseUser
            course_instructors = CourseUser.objects.filter(
                course=course, is_instructor=True
            ).values_list('user_id', flat=True)
            instructor_ids = set(staff_users.values_list('id', flat=True)) | set(course_instructors)
            self.fields['instructor'].queryset = User.objects.filter(id__in=instructor_ids).order_by('username')
        else:
            self.fields['instructor'].queryset = staff_users.order_by('username')

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get('semester')
        status = cleaned_data.get('status')

        # Only validate semester format if it's provided and not a Demo run
        if semester:
            is_demo = status == 'demo'
            if not is_demo and not re.match(r'^\d{4}-(SS|WS)$', semester):
                raise ValidationError("Semester must look like 2026-WS or 2026-SS.")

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
