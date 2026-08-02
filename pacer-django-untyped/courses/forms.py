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

    The course is fixed by the URL and passed at construction time; it is not
    a form field.  All fields match the spec's control-name contract.
    """

    title = forms.CharField(
        label="Title", max_length=255, widget=forms.TextInput()
    )
    semester = forms.CharField(
        label="Semester", max_length=20, required=False, widget=forms.TextInput()
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "—"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "—"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=None,  # Set by __init__
        required=False,
        empty_label="—",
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
        label="Weeks", initial=12, min_value=1
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks", required=False, initial="",
        help_text="Comma-separated week numbers to exclude from scheduling",
    )
    test_date_count = forms.IntegerField(
        label="Test date count", initial=6, min_value=0
    )

    SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

    def __init__(self, course, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        self._build_instructor_choices()

    def _build_instructor_choices(self):
        """
        Instructor candidates: every staff user plus every course instructor.

        The currently assigned instructor (if any) is always included.
        """
        _user_model = get_user_model()

        # Start with all staff users
        qs = _user_model.objects.filter(is_staff=True)

        # Add course instructors who may not have the staff role
        instructor_ids = list(self.course.course_users.filter(
            is_instructor=True
        ).values_list("user_id", flat=True))

        if instructor_ids:
            qs = qs | _user_model.objects.filter(id__in=instructor_ids)

        self.fields["instructor"].queryset = qs.distinct().order_by("username")

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks", "")
        if not raw.strip():
            return []
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        try:
            return [int(p) for p in parts]
        except ValueError as exc:
            raise forms.ValidationError(
                "Excluded weeks must be integers."
            ) from exc

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "")
        status = cleaned_data.get("status", "active")

        # Demo runs are exempt from the semester format rule
        if semester and status != "demo" and not self.SEMESTER_RE.match(semester):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )

        return cleaned_data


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
