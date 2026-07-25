"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
import re

from .models import CourseRun


class CourseRunForm(forms.ModelForm):

    def __init__(self, course, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        staff_users = User.objects.filter(is_staff=True)
        instructors = course.course_users.filter(is_instructor=True).values_list('user_id', flat=True)
        instructor_users = User.objects.filter(id__in=instructors)

        all_instructor_candidates = (staff_users | instructor_users).distinct().order_by('username')
        self.fields['instructor'].queryset = all_instructor_candidates

    def clean_semester(self):
        semester = self.cleaned_data.get('semester', '')
        status = self.cleaned_data.get('status', 'active')

        if not semester:
            if status != 'demo':
                raise ValidationError("Semester must look like 2026-WS or 2026-SS.")
            return semester

        if status == 'demo':
            return semester

        if not re.match(r'^\d{4}-(SS|WS)$', semester):
            raise ValidationError("Semester must look like 2026-WS or 2026-SS.")

        return semester

    class Meta:
        model = CourseRun
        fields = ['title', 'semester', 'study_program', 'course_level', 'instructor', 'status', 'start_date', 'end_date']
        widgets = {
            'title': forms.TextInput(attrs={'type': 'text'}),
            'semester': forms.TextInput(attrs={'type': 'text'}),
            'study_program': forms.Select(),
            'course_level': forms.Select(),
            'instructor': forms.Select(),
            'status': forms.Select(),
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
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
        label="Date of first test", widget=forms.DateInput(attrs={"type": "date", "name": "first_date"})
    )
    first_time = forms.TimeField(
        label="Time of test", widget=forms.TimeInput(attrs={"type": "time", "name": "first_time"})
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
