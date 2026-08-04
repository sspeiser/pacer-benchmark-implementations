"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from django import forms
from django.contrib.auth import get_user_model


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.

    Includes validation for semester format (YYYY-SS or YYYY-WS)
    unless status is Demo.
    
    Field names match the spec exactly for e2e testing:
    - title, semester, study_program, course_level, instructor, status
    - start_date, end_date, weeks, excluded_weeks, test_date_count
    """

    # Form control contract from spec
    title = forms.CharField(max_length=255, label="Title")
    semester = forms.CharField(
        max_length=9, 
        required=False, 
        label="Semester",
        help_text="Format: YYYY-SS or YYYY-WS (e.g., 2026-WS)"
    )
    study_program = forms.ChoiceField(
        choices=[('BIF', 'BIF'), ('BWI', 'BWI')],
        required=False,
        label="Study program"
    )
    course_level = forms.ChoiceField(
        choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')],
        required=False,
        label="Course level"
    )
    instructor = forms.ModelChoiceField(
        queryset=get_user_model().objects.none(),  # Will be set in __init__
        required=False,
        label="Instructor",
        empty_label="None"
    )
    status = forms.ChoiceField(
        choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
        initial='active',
        label="Status"
    )
    start_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        label="Start date"
    )
    end_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        label="End date"
    )
    weeks = forms.IntegerField(
        initial=12,
        min_value=1,
        max_value=52,
        label="Weeks",
        help_text="Number of weeks in this course run (default: 12)"
    )
    excluded_weeks = forms.JSONField(
        required=False,
        initial=list,
        label="Excluded weeks",
        help_text="JSON list of week numbers to omit from scheduling"
    )
    test_date_count = forms.IntegerField(
        initial=6,
        min_value=0,
        max_value=30,
        label="Test date count",
        help_text="Number of test dates in this course run (default: 6)"
    )

    def __init__(self, *args, **kwargs):
        from .models import CourseRun
        
        self.course = kwargs.pop('course', None)
        self.instance = kwargs.pop('instance', None)
        super().__init__(*args, **kwargs)

        # Filter instructor choices: staff users + course instructors
        if self.course is not None:
            from django.db.models import Q
            User = get_user_model()
            
            # Staff users + course instructors (via CourseUser model)
            instructor_queryset = User.objects.filter(
                Q(is_staff=True) | 
                Q(course_users__course=self.course, course_users__is_instructor=True)
            ).distinct().order_by('username')
            
            self.fields['instructor'].queryset = instructor_queryset

        # Load initial data from instance if editing
        if self.instance:
            self.initial.update({
                'title': self.instance.title,
                'semester': self.instance.semester or '',
                'study_program': self.instance.study_program or '',
                'course_level': self.instance.course_level or '',
                'instructor': self.instance.instructor,
                'status': self.instance.status or 'active',
                'start_date': self.instance.start_date,
                'end_date': self.instance.end_date,
                'weeks': self.instance.weeks,
                'excluded_weeks': self.instance.excluded_weeks,
                'test_date_count': self.instance.test_date_count,
            })

    def clean_semester(self):
        """Validate semester format: YYYY-SS or YYYY-WS"""
        import re
        from django.core.exceptions import ValidationError
        
        semester = self.cleaned_data.get('semester')
        status = self.cleaned_data.get('status', 'active')
        
        # Demo runs are exempt from format validation (Requirement 7)
        if status == 'demo':
            return semester or None
        
        # Require non-empty semester for non-Demo runs
        if not semester:
            raise ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        
        # Validate format: YYYY-SS or YYYY-WS
        pattern = r'^\d{4}-(SS|WS)$'
        if not re.match(pattern, semester):
            raise ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        
        return semester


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
