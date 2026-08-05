"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model


class CourseRunForm(forms.Form):
    """
    Form for creating and editing a course run.
    """

    SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

    title = forms.CharField(
        label="Title",
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "—"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select(),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "—"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select(),
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        required=False,
        queryset=None,  # set in __init__ via get_instructor_queryset()
        widget=forms.Select(attrs={"name": "instructor"}),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select(),
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks (comma-separated)",
        required=False,
        initial="",
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
    )

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        if course:
            self.fields["instructor"].queryset = self._get_instructor_queryset(course)

    def _get_instructor_queryset(self, course):
        """
        Get instructor candidates: staff users + course instructors.
        """
        User = get_user_model()
        qs = User.objects.filter(is_staff=True)
        # Also add all instructors of this course
        from .models import CourseUser
        instructor_users = (CourseUser.objects
            .filter(course=course, is_instructor=True)
            .values_list("user_id", flat=True))
        if instructor_users:
            qs = qs | User.objects.filter(id__in=instructor_users)
        return qs.distinct().order_by("username")

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", "active")

        # Semester format validation: required for non-demo runs if provided
        if semester and status != "demo" and not self.SEMESTER_RE.match(semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )

        return cleaned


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
