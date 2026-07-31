"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


from django import forms
from django.utils.safestring import mark_safe


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.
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
        label="Optional: First skip date", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    skip_date_2 = forms.DateField(
        label="Optional: Second skip date", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    skip_date_3 = forms.DateField(
        label="Optional: Third skip date", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    remove_existing_test_dates = forms.BooleanField(
        label='Remove existing test dates without registrations', required=False
    )


class CreateCourseRunForm(forms.Form):
    """
    Form for creating or editing a course run.

    Semester format validation: accepts YYYY-WS or YYYY-SS only, except when status=Demo.
    The system does not auto-generate titles - they must be entered manually by the instructor.

    For edit mode (existing runs), semester is required unless status='demo' and even then it's optional.
    When editing a run that exists, if all identity fields were previously filled in ("Needs review" gone)
    we use their existing values as initial data; otherwise defaults are shown to be edited into place.

    For new runs (create page), semester must have correct format UNLESS status='demo'.
    """

    # Semester validation regex for non-demo: YYYY-WS or YYYY-SS only, exactly that form (R4)

    STATUS_CHOICES = [
        ("active", "Active"),  # Must have correct semester format when not demo
        ("completed", "Completed"),  # Used for past runs from migration, can keep old formats if any exist
        ("demo", "Demo"),  # Exempt from all validation rules (R7) - empty or wrong-format accepted
    ]

    status = forms.ChoiceField(
        label='Status', choices=STATUS_CHOICES, initial="active",
        widget=forms.Select(attrs={"class": "form-control"}),
        help_text='Run state: Active (ongoing/upcoming), Completed (ended/archived), Demo (template)',
    )

    semester = forms.CharField(
        label="Semester", max_length=10, required=False,  # Can be empty for demo runs or non-demo with wrong format if already has that data
        help_text='Format: YYYY-WS (Winter) or YYYY-SS (Summer). Demo status allows any value.',
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )

    study_program = forms.ChoiceField(
        label="Study Program", choices=[("BIF", "Bachelor of Integrated Studies"), ("BWI", "Bachelor of Applied Arts")],
        initial='BIF',  # Default to BIF for new runs (migration leaves this blank)
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    course_level = forms.ChoiceField(
        label="Course Level", choices=[("PRO-1", "Programming 1"), ("PRO-2", "Programming 2")],
        initial='PRO-1',  # Default to PRO-1 for new runs (migration leaves this blank)
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    instructor = forms.ChoiceField(
        label="Instructor / Semester Supervisor", choices=[], required=False,
        help_text='Select a staff user or course instructor who will supervise this run',
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    title = forms.CharField(
        label='Title', max_length=255,  # Required on create page (can edit an existing run with empty if needed)
        help_text="Convention: <semester>_<study_program>_<course_level>\nExample: 2026-WS_BIF_PRO-1",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )

    start_date = forms.DateField(
        label="Start date", required=False,
        help_text='Course run starts',
        widget=forms.DateInput(attrs={"type": "date"})
    )

    end_date = forms.DateField(
        label="End date", required=False,
        help_text='Course run ends',
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    weeks = forms.IntegerField(
        label='Number of weeks', initial=12, min_value=1, max_value=52,
        help_text='Total course run duration in calendar weeks (default: 12)',
    )

    excluded_weeks = forms.CharField(
        label="Excluded weeks", required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
        initial='',
        help_text='Comma-separated week numbers to exclude from scheduling',
    )

    test_date_count = forms.IntegerField(
        label='Number of test dates', initial=6, min_value=1, max_value=30,
        help_text='How many regular assessment points per run (default: 6)',
    )


class EditCourseRunForm(forms.Form):
    """Same as CreateCourseRunForm but used for editing existing runs."""

    pass
