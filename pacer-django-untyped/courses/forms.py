"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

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


SEMINAR_REGEX = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating or editing a course run.
    
    Collects identity attributes, dates, and scheduling parameters.
    Validates semester format unless status is Demo.
    """

    class Meta:
        model = CourseRun
        fields = [
            "title", "semester", "study_program", "course_level",
            "instructor", "status", "start_date", "end_date",
            "weeks", "excluded_weeks", "test_date_count"
        ]
        widgets = {
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"type": "number", "min": 1}),
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(attrs={"type": "number", "min": 0, "max": 30}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        
        # Populate instructor choices: staff users + course instructors
        self._populate_instructor_choices()
        
        # Set defaults for empty form (not initial data)
        if not self.instance.pk:
            self.fields["status"].initial = CourseRun.Status.ACTIVE
            self.fields["weeks"].initial = 12
            self.fields["excluded_weeks"].initial = []
            self.fields["test_date_count"].initial = 6

    def _populate_instructor_choices(self):
        """Set instructor field choices to staff users + course instructors."""
        if self.course is None:
            return
        
        from .models import CourseUser
        
        # Get all staff users
        staff_users = User.objects.filter(is_staff=True)
        
        # Get all course instructors (may include non-staff)
        course_instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)
        
        # Combine unique user IDs
        all_user_ids = set(staff_users.values_list("id", flat=True)) | set(course_instructor_ids)
        
        if self.instance.pk and self.instance.instructor_id:
            # Ensure currently assigned instructor is in the options
            all_user_ids.add(self.instance.instructor_id)
        
        # Build queryset sorted by username
        user_queryset = User.objects.filter(id__in=all_user_ids).order_by("username")
        
        self.fields["instructor"].queryset = user_queryset

    def clean_semester(self):
        """Validate semester format (YYYY-SS or YYYY-WS) unless status is Demo.
        
        Note: Final validation is done in clean() since we need both cleaned
        fields available for cross-field validation.
        """
        semester = self.cleaned_data.get("semester", "")
        
        # Empty semester is always allowed (Needs review)
        if not semester:
            return semester
        
        # Use raw POST data to check status - cleaned_data may not have it yet
        status = self.data.get("status")
        if status == CourseRun.Status.DEMO:
            return semester
        
        # Validate format for non-Demo runs
        if not SEMINAR_REGEX.match(semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        
        return semester

    def clean(self):
        """Cross-field validation."""
        cleaned_data = super().clean()
        
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")
        
        # Validate date range
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date:
            if start_date >= end_date:
                self.add_error("end_date", "End date must be after start date.")
        
        return cleaned_data

