"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from django import forms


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

    Fields match the spec requirements for identity attributes
    (semester, study_program, course_level, instructor) and status.
    """

    # Identity fields as per spec
    title = forms.CharField(
        max_length=255,
        label="Title",
        help_text='e.g., "2026-WS_BIF_PRO-1"',
    )

    semester = forms.CharField(
        max_length=10,
        required=False,
        label="Semester",
        help_text="Format: 2026-WS or 2026-SS",
    )

    STUDY_PROGRAM_CHOICES = [("BIF", "BIF"), ("BWI", "BWI")]
    study_program = forms.ChoiceField(
        choices=STUDY_PROGRAM_CHOICES,
        required=False,
        label="Study program",
    )

    COURSE_LEVEL_CHOICES = [("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")]
    course_level = forms.ChoiceField(
        choices=COURSE_LEVEL_CHOICES,
        required=False,
        label="Course level",
    )

    # Instructor will be set in the view based on available users
    instructor_id = forms.IntegerField(
        required=False,
        widget=forms.Select(),
        label="Instructor",
    )

    STATUS_CHOICES = [
        ("active", "Active"),
        ("completed", "Completed"),
        ("demo", "Demo"),
    ]
    status = forms.ChoiceField(
        choices=STATUS_CHOICES,
        initial="active",
        label="Status",
    )

    # Schedule fields
    start_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    weeks = forms.IntegerField(
        initial=12,
        min_value=1,
        max_value=52,
        label="Weeks",
    )

    excluded_weeks = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "[]", "class": "json-input"}),
        label="Excluded weeks (comma-separated numbers)",
    )

    test_date_count = forms.IntegerField(
        initial=6,
        min_value=1,
        max_value=30,
        label="Test date count",
    )

    def clean_semester(self):
        """Validate semester format unless status is Demo."""
        import re

        semester = self.cleaned_data.get("semester")
        status = self.cleaned_data.get("status", "")

        # Demo runs are exempt from the semester format rule
        if status == "demo":
            return semester or ""

        # For non-Demo runs, validate format: YYYY-SS or YYYY-WS
        if semester and not re.match(r"^\d{4}-(SS|WS)$", semester):
            raise forms.ValidationError("Semester must look like 2026-WS or 2026-SS.")

        return semester or ""

    def clean(self):
        """Cross-field validation."""
        cleaned_data = super().clean()

        # Ensure end_date >= start_date
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")

        if start_date and end_date and end_date < start_date:
            raise forms.ValidationError(
                "End date must be after or equal to start date."
            )

        return cleaned_data


class CourseRunTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    Controls the first date, time, interval between tests, and count.
    Field names match spec requirements: first_date, first_time, interval, number_of_tests
    """

    first_date = forms.DateField(
        label="First date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    first_time = forms.TimeField(
        label="First time",
        widget=forms.TimeInput(attrs={"type": "time"}),
    )

    interval = forms.IntegerField(
        label="Interval (weeks between tests)",
        min_value=1,
        max_value=30,
    )

    number_of_tests = forms.IntegerField(
        label="Number of test dates to generate",
        min_value=1,
        max_value=30,
    )
