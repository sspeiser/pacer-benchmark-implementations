"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



from django import forms


class CourseRunForm(forms.Form):
    """
    Form for creating and editing a course run.

    Fields match exactly those specified in the interface contract:
        - title (text)
        - semester (regex validated unless demo status)
        - study_program (select: BIF, BWI)
        - course_level (select: PRO-1, PRO-2)
        - instructor (select of all staff + course instructors)
        - status (select: active/completed/demo; default=active)
        - start_date (date)
        - end_date (date)

    Semester validation rules:
        - Format must match ^\\d{4}-(SS|WS)$ unless run.status is 'demo'
        - Demo runs are exempt from semester format requirement entirely
    """

    title = forms.CharField(
        label="Title", max_length=255, widget=forms.TextInput(attrs={})
    )

    semester = forms.CharField(
        label="Semester",
        required=True,
        help_text=_("e.g., '2026-WS' or '2026-SS'",),
        widget=forms.TextInput(attrs={"placeholder": "YYYY-WS"}),
    )

    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
        required=True,
        initial=("BIF",),  # Use first option as default to avoid blank selection on submit
    )

    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=True,
        initial=("PRO-1",),  # Use first option as default to avoid blank selection on submit
    )

    instructor = forms.ChoiceField(
        label="Instructor",
        choices=[("", "")] + [],  # Will be populated dynamically in view with all staff usernames and course instructors
        required=True,
    )

    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial=("active",),  # Default to Active (but stored as lowercase)
        widget=forms.Select(attrs={"class": ""}),
    )

    start_date = forms.DateField(
        label="Start date", required=True, widget=forms.DateInput(attrs={"type": "date"})
    )

    end_date = forms.DateField(
        label="End date", required=True, widget=forms.DateInput(attrs={"type": "date"})
    )


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        skip_date_1/2/3: Optional dates to skip
    """

    first_date = forms.DateField(
        label="First date", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="First time", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval (weeks between tests)", min_value=1, max_value=30, initial=4
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates", min_value=1, max_value=30, initial=6
    )
