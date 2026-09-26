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
from django.db.models import Q

from .models import Course, CourseRun


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields:
        title: Free-text identifier (e.g., 2026-WS_BIF_PRO-1)
        semester: YYYY-SS or YYYY-WS format (relaxed for Demo status)
        study_program: BIF or BWI
        course_level: PRO-1 or PRO-2
        instructor: Staff users + course instructors
        status: active/completed/demo
        start_date: Date picker
        end_date: Date picker
        weeks: Integer, default 12
        excluded_weeks: JSON list of week numbers to omit
        test_date_count: Integer, default 6
    """

    class Meta:
        model = CourseRun
        fields = [
            "title",
            "semester",
            "study_program",
            "course_level",
            "instructor",
            "status",
            "start_date",
            "end_date",
            "weeks",
            "excluded_weeks",
            "test_date_count",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "semester": forms.TextInput(attrs={"class": "form-control"}),
            "study_program": forms.Select(attrs={"class": "form-control"}),
            "course_level": forms.Select(attrs={"class": "form-control"}),
            "instructor": forms.Select(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "start_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "end_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "weeks": forms.NumberInput(attrs={"class": "form-control"}),
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        # Extract course from kwargs to use for instructor choices
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        
        # Set up instructor choices: staff users + course instructors
        if self.course:
            self.fields["instructor"].queryset = self.get_instructor_queryset()
        
        # Default values
        self.fields["status"].initial = CourseRun.Status.ACTIVE
        self.fields["weeks"].initial = 12
        self.fields["test_date_count"].initial = 6
        self.fields["excluded_weeks"].initial = []

    def get_instructor_queryset(self):
        """
        Get queryset of valid instructors: staff users + course instructors.
        
        Requirement 6: "every staff user of the application together with 
        every instructor of the course."
        """
        from accounts.models import User
        
        qs = User.objects.filter(
            Q(is_staff=True) | 
            Q(**{"course_users__course": self.course, "course_users__is_instructor": True})
        ).distinct()
        
        # Ensure current instructor (if any) is always included
        if self.instance.pk and self.instance.instructor_id:
            qs = qs | User.objects.filter(pk=self.instance.instructor_id)
        
        return qs.order_by("username")
    
    def clean_semester(self):
        """
        Validate semester format: must match YYYY-SS or YYYY-WS.
        
        Requirement 7: Demo runs are exempt from this validation.
        """
        semester = self.cleaned_data.get("semester", "").strip()
        status = self.cleaned_data.get("status", CourseRun.Status.ACTIVE)
        
        # Empty semester is allowed
        if not semester:
            return semester
        
        # Demo runs are exempt from format validation
        if status == CourseRun.Status.DEMO:
            return semester
        
        # Validate format: 4-digit year, hyphen, SS or WS (uppercase)
        pattern = r"^\d{4}-(SS|WS)$"
        if not re.match(pattern, semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        
        return semester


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
