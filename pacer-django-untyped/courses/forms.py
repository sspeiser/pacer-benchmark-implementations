"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


from django import forms
from django.core.exceptions import ValidationError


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


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.
    """
    title = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"placeholder": "e.g., 2026-WS_BIF_PRO-1"}))
    semester = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "YYYY-SS or YYYY-WS"}),
    )
    study_program = forms.ChoiceField(
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.ChoiceField(
        choices=[],
        required=False,
        label="Instructor",
    )
    status = forms.ChoiceField(
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    start_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    weeks = forms.IntegerField(initial=12)
    excluded_weeks = forms.CharField(
        required=False,
        help_text="Comma-separated list of week numbers to exclude",
        widget=forms.TextInput(),
    )
    test_date_count = forms.IntegerField(initial=6)

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")

        if status != "demo" and semester:
            import re
            if not re.match(r"^\d{4}-(SS|WS)$", semester):
                self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

        return cleaned_data
