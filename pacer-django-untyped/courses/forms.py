"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.conf import settings

from .models import CourseRun, CourseUser

SEMESTER_PATTERN = re.compile(r'^\d{4}-(SS|WS)$')


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.
    
    Fields include identity attributes (semester, study_program, course_level,
    instructor) plus status and scheduling parameters.
    """

    class Meta:
        model = CourseRun
        fields = [
            'title', 'semester', 'study_program', 'course_level',
            'instructor', 'status', 'start_date', 'end_date',
            'weeks', 'test_date_count'
        ]
        widgets = {
            'title': forms.TextInput(attrs={'type': 'text'}),
            'semester': forms.TextInput(attrs={'type': 'text'}),
            'study_program': forms.Select(),
            'course_level': forms.Select(),
            'instructor': forms.Select(),
            'status': forms.Select(),
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
            'weeks': forms.NumberInput(attrs={'type': 'number', 'min': 1}),
            'test_date_count': forms.NumberInput(attrs={'type': 'number', 'min': 1}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        
        # Populate instructor choices: staff users + course instructors
        if course:
            self.fields['instructor'].queryset = self._get_instructor_candidates(course)
        
        # Default values for fields not in request.POST that are required
        if 'weeks' not in self.initial and 'weeks' not in kwargs.get('initial', {}):
            self.fields['weeks'].initial = 12
        if 'test_date_count' not in self.initial and 'test_date_count' not in kwargs.get('initial', {}):
            self.fields['test_date_count'].initial = 6
        if 'status' not in self.initial and 'status' not in kwargs.get('initial', {}):
            self.fields['status'].initial = CourseRun.Status.ACTIVE

    def _get_instructor_candidates(self, course):
        """
        Get instructor candidates: all staff users plus course instructors.
        """
        User = settings.AUTH_USER_MODEL if isinstance(settings.AUTH_USER_MODEL, str) else settings.AUTH_USER_MODEL
        # Import here to avoid circular imports
        from django.contrib.auth import get_user_model
        UserModel = get_user_model()
        
        # Start with staff users
        candidates = UserModel.objects.filter(is_staff=True)
        
        # Add course instructors (who may not be staff)
        course_instructors = CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list('user_id', flat=True)
        
        candidates = candidates | UserModel.objects.filter(id__in=course_instructors)
        
        # Ensure current assignment is included if instance exists
        if self.instance and self.instance.instructor_id:
            candidates = candidates | UserModel.objects.filter(id=self.instance.instructor_id)
        
        return candidates.distinct().order_by('username')

    def clean(self):
        """
        Cross-field validation: validate semester format unless status is Demo.
        """
        cleaned_data = super().clean()
        semester = cleaned_data.get('semester', '')
        status = cleaned_data.get('status', 'active')
        
        # Demo runs are exempt from the semester format rule
        if status != CourseRun.Status.DEMO:
            # Empty semester is allowed (will show as Needs review)
            if semester and not SEMESTER_PATTERN.match(semester):
                self.add_error(
                    'semester',
                    "Semester must look like 2026-WS or 2026-SS."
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
