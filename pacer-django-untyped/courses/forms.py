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
# Regex for semester format: 4-digit year + hyphen + SS or WS
SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")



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
    Form for creating/editing a course run with identity attributes.

    Validates semester format unless the run status is Demo.
    The instructor select offers every staff user plus every course instructor.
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
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"type": "number", "min": 1}),
            "excluded_weeks": forms.Textarea(attrs={"rows": 2, "placeholder": "e.g., [3, 7]"}),
            "test_date_count": forms.NumberInput(attrs={"type": "number", "min": 0}),
        }

    def __init__(self, *args, **kwargs):
        # Extract course from kwargs to populate instructor choices
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        if self.course:
            self._populate_instructor_choices()

    def _populate_instructor_choices(self):
        """
        Populate the instructor dropdown with all staff users plus all course instructors.
        """
        # Get all staff users (including superusers who have is_staff=True)
        staff_users = User.objects.filter(is_staff=True).order_by("username")

        # Get all instructors of this course (whether or not they are staff)
        course_instructors = (
            CourseUser.objects.filter(
                course=self.course,
                is_instructor=True,
            )
            .values_list("user_id", flat=True)
        )

        # Union: staff + course instructors
        instructor_ids = set(staff_users.values_list("id", flat=True)) | set(course_instructors)
        all_instructors = User.objects.filter(id__in=instructor_ids).order_by("username")

        self.fields["instructor"].queryset = all_instructors

    def clean_excluded_weeks(self):
        """
        Handle empty excluded_weeks by returning an empty list.
        """
        value = self.cleaned_data.get("excluded_weeks")
        # Empty string or None -> return default empty list
        if not value:
            return []
        # If JSON was submitted, it's already parsed
        return value

    def clean(self):
        """
        Cross-field validation: semester format unless status is Demo.
        """
        cleaned_data = super().clean()
        semester = (cleaned_data.get("semester") or "").strip()
        status = cleaned_data.get("status", "active")

        # If empty or not set, no format validation needed
        if not semester:
            return cleaned_data

        # Demo runs are exempt from semester format validation
        if status == CourseRun.Status.DEMO:
            return cleaned_data

        # For non-Demo runs, validate the format
        if not SEMESTER_PATTERN.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS."
            )

        return cleaned_data
