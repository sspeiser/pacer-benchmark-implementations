"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, CourseUser

User = get_user_model()


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields: title, semester, study_program, course_level,
    instructor, status, start_date, end_date.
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
            'title': forms.TextInput(attrs={'type': 'text', 'placeholder': 'e.g. 2026-WS_BIF_PRO-1'}),
            'semester': forms.TextInput(attrs={'type': 'text', 'placeholder': 'e.g. 2026-SS or 2026-WS'}),
            'study_program': forms.Select(),
            'course_level': forms.Select(),
            'instructor': forms.Select(),
            'status': forms.Select(),
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        course = kwargs.pop('course', None)
        super().__init__(*args, **kwargs)
        self.course = course

        if course:
            # Instructor options: all staff users + all course instructors
            staff_users = User.objects.filter(is_staff=True).distinct()
            course_instructors = CourseUser.objects.filter(
                course=course, is_instructor=True
            ).values_list('user_id', flat=True)
            instructor_ids = set(staff_users.values_list('id', flat=True)) | set(course_instructors)
            # Ensure current instructor (if any) is always included
            if self.instance and self.instance.instructor_id:
                instructor_ids.add(self.instance.instructor_id)
            instructors = User.objects.filter(id__in=instructor_ids).order_by('username')
            self.fields['instructor'].queryset = instructors

    def clean_semester(self):
        """
        Validate semester format.
        Format must be YYYY-SS or YYYY-WS (e.g., 2026-WS).
        Demo runs are exempt from this rule - enforced in clean().
        """
        semester = self.cleaned_data.get('semester', '')

        # Empty semester should not trigger format error
        if not semester:
            return semester

        # Validate against the required pattern: 4-digit year, hyphen, uppercase SS or WS
        pattern = r'^\d{4}-(SS|WS)$'
        if not re.match(pattern, semester):
            raise forms.ValidationError(
                'Semester must look like 2026-WS or 2026-SS.'
            )

        return semester

    def clean(self):
        """
        Cross-field validation: Demo status exempts semester from format rule.
        """
        cleaned_data = super().clean()
        
        # If status is Demo, we need to undo any semester validation error
        status = cleaned_data.get('status', 'active')
        if status == CourseRun.Status.DEMO:
            # Remove any semester errors that were raised in clean_semester
            if 'semester' in self._errors:
                del self._errors['semester']
            # Redo semester cleaning without format check for Demo
            cleaned_data['semester'] = self.cleaned_data.get('semester', '')
        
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
