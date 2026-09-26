"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model

User = get_user_model()


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.

    Fields:
        title: Free-text identifier for the run
        semester: Semester in YYYY-SS or YYYY-WS format (enforced for non-Demo)
        study_program: Study program code
        course_level: Course level code
        instructor: Assigned instructor/user
        status: Run status (active, completed, demo)
        start_date: Start date of the run
        end_date: End date of the run
    """

    title = forms.CharField(
        max_length=255,
        label="Title",
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    semester = forms.CharField(
        max_length=20,
        label="Semester",
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    study_program = forms.ChoiceField(
        choices=[("", "--- Select ---")] + [("BIF", "BIF"), ("BWI", "BWI")],
        label="Study program",
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    course_level = forms.ChoiceField(
        choices=[("", "--- Select ---")] + [("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        label="Course level",
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    status = forms.ChoiceField(
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        label="Status",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
    SEMESTER_ERROR_MSG = "Semester must look like 2026-WS or 2026-SS."

    def __init__(self, *args, course=None, instructor_candidates=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        self.instructor_candidates = instructor_candidates or []

        # Build instructor choices
        instructor_options = [("", "--- Select ---")]
        for user in instructor_candidates:
            instructor_options.append((str(user.id), user.username))
        self.fields["instructor"] = forms.ChoiceField(
            choices=instructor_options,
            label="Instructor",
            required=False,
            widget=forms.Select(attrs={"class": "form-select"}),
        )

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester", "") or ""
        status = cleaned.get("status", "active")

        # Validate semester format - exempt for Demo runs
        if status != "demo" and semester:
            if not self.SEMESTER_PATTERN.match(semester):
                raise forms.ValidationError(self.SEMESTER_ERROR_MSG)

        return cleaned

    def get_instructor_id(self, cleaned_data=None):
        """Get instructor user ID from cleaned data."""
        data = cleaned_data or self.cleaned_data
        instructor_id = data.get("instructor")
        if instructor_id:
            try:
                return int(instructor_id)
            except (ValueError, TypeError):
                pass
        return None

    def get_study_program(self, cleaned_data=None):
        """Get study program from cleaned data."""
        data = cleaned_data or self.cleaned_data
        val = data.get("study_program")
        return val if val else None

    def get_course_level(self, cleaned_data=None):
        """Get course level from cleaned data."""
        data = cleaned_data or self.cleaned_data
        val = data.get("course_level")
        return val if val else None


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
