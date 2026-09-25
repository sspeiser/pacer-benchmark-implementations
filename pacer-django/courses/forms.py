"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING, Any

from django import forms
from django.db.models import QuerySet

from .models import CourseRun

if TYPE_CHECKING:
    from accounts.models import User


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.
    
    Collects identity attributes (semester, study program, course level,
    instructor, status) plus scheduling parameters.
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
        widgets = {
            'title': forms.TextInput(attrs={'class': 'input'}),
            'semester': forms.TextInput(attrs={'class': 'input'}),
            'study_program': forms.Select(attrs={'class': 'select'}),
            'course_level': forms.Select(attrs={'class': 'select'}),
            'instructor': forms.Select(attrs={'class': 'select'}),
            'status': forms.Select(attrs={'class': 'select'}),
            'start_date': forms.DateInput(attrs={'type': 'date', 'class': 'input'}),
            'end_date': forms.DateInput(attrs={'type': 'date', 'class': 'input'}),
            'weeks': forms.NumberInput(attrs={'type': 'number', 'class': 'input'}),
            'excluded_weeks': forms.Textarea(attrs={'rows': 2, 'class': 'input'}),
            'test_date_count': forms.NumberInput(attrs={'type': 'number', 'class': 'input'}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.course = kwargs.pop('course', None)
        super().__init__(*args, **kwargs)
        
        # Build instructor choices: staff users + course instructors
        if self.course is not None:
            from accounts.models import User as UserModel
            from .models import CourseUser
            
            qs = UserModel.objects.filter(is_staff=True).distinct()
            course_instructors = UserModel.objects.filter(
                course_users__course=self.course,
                course_users__is_instructor=True
            ).distinct()
            qs = qs | course_instructors
            qs = qs.distinct().order_by('username')
            
            # Ensure current instructor (if any) is always in options
            if self.instance and self.instance.pk and self.instance.instructor_id:
                qs = qs | UserModel.objects.filter(pk=self.instance.instructor_id)
            
            self.fields['instructor'].queryset = qs
        
        # Excluded weeks as simple comma-separated text
        if self.instance and self.instance.pk:
            ew = self.instance.excluded_weeks or []
            self.initial['excluded_weeks'] = ', '.join(str(w) for w in ew)
    
    def clean_excluded_weeks(self) -> list[int]:
        """Parse excluded weeks from comma-separated string or list."""
        value = self.cleaned_data.get('excluded_weeks', '')
        # Already a list (e.g., when editing existing run)
        if isinstance(value, list):
            return value
        # Handle empty/whitespace strings
        if not value or not str(value).strip():
            return []
        try:
            return [int(w.strip()) for w in str(value).split(',') if w.strip()]
        except (ValueError, TypeError):
            return []
    
    def clean_semester(self) -> str | None:
        """Strip whitespace from semester. Format validation happens in clean()."""
        semester = self.cleaned_data.get('semester', '')
        if not semester or not semester.strip():
            return None
        return semester.strip()
    
    def clean(self) -> dict[str, Any]:
        """Cross-field validation."""
        cleaned = super().clean()
        
        # Validate semester format unless status is Demo (Requirement 7)
        semester = cleaned.get('semester')
        status = cleaned.get('status')
        
        if semester and status != 'demo':
            pattern = r'^\d{4}-(SS|WS)$'
            if not re.match(pattern, str(semester)):
                self.add_error('semester', "Semester must look like 2026-WS or 2026-SS.")
        
        # Validate date range
        start_date = cleaned.get('start_date')
        end_date = cleaned.get('end_date')
        if start_date and end_date:
            if end_date <= start_date:
                self.add_error('end_date', 'End date must be after start date.')
        
        return cleaned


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
