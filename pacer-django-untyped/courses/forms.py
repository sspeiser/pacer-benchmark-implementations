"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """
    Form for creating and editing a course run.

    The course is fixed by the URL and not a form field.
    """

    title = forms.CharField(
        label="Title",
        widget=forms.TextInput(attrs={"maxlength": "255"}),
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        widget=forms.TextInput(attrs={"maxlength": "9"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "---"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "---"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        required=False,
        queryset=None,  # Set by view via set_instructor_choices()
        empty_label="---",
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    start_date = forms.DateField(
        label="Start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", widget=forms.DateInput(attrs={"type": "date"})
    )
    weeks = forms.IntegerField(
        label="Weeks", initial=12, min_value=1, max_value=52,
        widget=forms.NumberInput(attrs={"type": "number"}),
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        widget=forms.TextInput(attrs={"placeholder": "Comma-separated, e.g. 3,7"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count", initial=6, min_value=0, max_value=30,
        widget=forms.NumberInput(attrs={"type": "number"}),
    )

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

    def set_instructor_choices(self, queryset):
        """Set the instructor field's choices (called by view with merged staff + instructors)."""
        self.fields["instructor"].queryset = queryset

    def clean(self):
        cleaned_data = super().clean()

        semester = cleaned_data.get("semester", "").strip()
        status = cleaned_data.get("status", "active")

        # Demo runs are exempt from the semester format rule
        if status != "demo" and semester and not SEMESTER_PATTERN.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )

        cleaned_data["semester"] = semester
        return cleaned_data

    def clean_excluded_weeks(self):
        value = self.cleaned_data.get("excluded_weeks", "").strip()
        if not value:
            return []
        try:
            weeks = [int(w.strip()) for w in value.split(",")]
            return weeks
        except ValueError:
            raise forms.ValidationError(
                "Excluded weeks must be comma-separated integers."
            ) from None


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
