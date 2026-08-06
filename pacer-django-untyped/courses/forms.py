"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.conf import settings


class CourseRunForm(forms.Form):
    """
    Form for creating or editing a course run.

    Fields:
        title: Free-text identifier for the run
        semester: Semester in format YYYY-SS or YYYY-WS (exempt for Demo status)
        study_program: Study program choice
        course_level: Course level choice
        instructor: Assigned instructor
        status: Run lifecycle status
        start_date: Start date of the run
        end_date: End date of the run
    """

    SEMESTER_PATTERN = re.compile(r'^\d{4}-(SS|WS)$')

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"class": "input"}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=9,
        required=False,
        widget=forms.TextInput(attrs={"class": "input", "placeholder": "e.g., 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "-- Select --")],
        required=False,
        widget=forms.Select(attrs={"class": "input"}),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "-- Select --")],
        required=False,
        widget=forms.Select(attrs={"class": "input"}),
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        required=False,
        empty_label="-- Select --",
        queryset=None,  # Set in __init__
        widget=forms.Select(attrs={"class": "input"}),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select(attrs={"class": "input"}),
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date", "class": "input"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date", "class": "input"}),
    )

    def __init__(self, *args, **kwargs):
        # The course is passed so we can build instructor choices
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        # Study program choices
        self.fields["study_program"].choices = [
            ("", "-- Select --"),
            ("BIF", "BIF"),
            ("BWI", "BWI"),
        ]

        # Course level choices
        self.fields["course_level"].choices = [
            ("", "-- Select --"),
            ("PRO-1", "PRO-1"),
            ("PRO-2", "PRO-2"),
        ]

        # Instructor choices: staff users + course instructors
        if self.course:
            from .models import CourseUser, User

            instructor_pks = set()
            # All staff users
            instructor_pks.update(
                User.objects.filter(is_staff=True).values_list("id", flat=True)
            )
            # All instructors of this course
            instructor_pks.update(
                CourseUser.objects.filter(
                    course=self.course, is_instructor=True
                ).values_list("user_id", flat=True)
            )
            self.fields["instructor"].queryset = User.objects.filter(
                pk__in=instructor_pks
            ).distinct().order_by("username")

    @property
    def instance(self):
        """Return the bound model instance if available."""
        return getattr(self, "_instance", None)

    @instance.setter
    def instance(self, value):
        self._instance = value

    def clean_semester(self):
        """Validate semester format unless status is Demo."""
        semester = self.cleaned_data.get("semester", "").strip()
        status = self.cleaned_data.get("status", "active")

        # Empty semester is OK (will show Needs review)
        if not semester:
            return semester

        # Demo runs are exempt from format validation
        if status == "demo":
            return semester

        # For non-Demo runs, enforce format
        if not self.SEMESTER_PATTERN.match(semester):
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
