"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re
from datetime import date, time

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun


User = get_user_model()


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


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Handles identity attributes (semester, study program, course level,
    instructor, status) and scheduling parameters.
    """

    SEMESTER_PATTERN = re.compile(r'^\d{4}-(SS|WS)$')
    SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."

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
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'semester': forms.TextInput(attrs={'class': 'form-control'}),
            'start_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'end_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'weeks': forms.NumberInput(attrs={'min': 1, 'class': 'form-control'}),
            'test_date_count': forms.NumberInput(attrs={'min': 1, 'class': 'form-control'}),
        }

    def save(self, commit=True):
        """
        Override save to set the course on the instance.
        
        The course is determined by the view context, not the form.
        Also handles excluded_weeks conversion from string to list.
        """
        instance = super().save(commit=False)
        if self.course:
            instance.course = self.course
        
        # Ensure excluded_weeks is always a list
        ew = getattr(instance, 'excluded_weeks', None)
        if ew is None or (isinstance(ew, str) and not ew.strip()):
            instance.excluded_weeks = []
        elif isinstance(ew, str):
            import json
            try:
                parsed = json.loads(ew)
                instance.excluded_weeks = parsed if isinstance(parsed, list) else []
            except (json.JSONDecodeError, TypeError):
                instance.excluded_weeks = []
        
        if commit:
            instance.save()
        return instance

    def __init__(self, *args, course=None, **kwargs):
        """
        Initialize form with course context.

        Args:
            course: The course that this run belongs to (used for instructor choices)
        """
        super().__init__(*args, **kwargs)
        self.course = course

        if course:
            self._populate_instructor_choices(course)

    def _populate_instructor_choices(self, course):
        """
        Populate instructor dropdown with all staff users and course instructors.

        Requirement 6: every staff user of the application together with
        every instructor of the course.
        """
        # Staff users (is_staff=True including superusers)
        staff_users = User.objects.filter(is_staff=True)
        # Course instructors
        course_instructors = course.course_users.filter(is_instructor=True).values_list(
            'user_id', flat=True
        )
        
        # Combine: all staff + all course instructors, deduplicated
        candidate_ids = set(staff_users.values_list('id', flat=True)) | set(course_instructors)
        candidates = User.objects.filter(id__in=candidate_ids).order_by('username')
        
        self.fields['instructor'].queryset = candidates
        
        # Ensure currently assigned instructor is in options (if editing)
        if self.instance and self.instance.instructor_id:
            qs_list = list(self.fields['instructor'].queryset)
            existing_ids = {u.id for u in qs_list}
            try:
                current_instructor = User.objects.get(pk=self.instance.instructor_id)
                if self.instance.instructor_id not in existing_ids:
                    # Add current instructor to queryset
                    from django.db.models import Q
                    self.fields['instructor'].queryset = self.fields['instructor'].queryset |\
                        User.objects.filter(pk=existing_ids - {self.instance.instructor_id}).union(
                            User.objects.filter(pk=self.instance.instructor_id)
                        )
            except User.DoesNotExist:
                pass

    def clean_semester(self):
        """
        Validate semester format unless status is Demo.

        Requirement 7: Demo runs are exempt from the semester format rule.
        """
        semester = self.cleaned_data.get('semester', '') or ''
        
        # Only validate if semester is non-empty
        if not semester.strip():
            return semester
        
        # Need to get status - might be in cleaned_data or from the form data directly
        status = self.cleaned_data.get('status', None)
        if status is None:
            # Fallback: try getting from initial/form data
            status = self.data.get('status', '')
        
        # Demo runs skip validation
        if status == CourseRun.Status.DEMO:
            return semester
        
        # For non-Demo runs, enforce format
        if not self.SEMESTER_PATTERN.match(semester):
            raise forms.ValidationError(self.SEMESTER_ERROR)
        
        return semester
