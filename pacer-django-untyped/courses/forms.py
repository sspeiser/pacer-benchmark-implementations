"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms
from django.contrib.auth import get_user_model


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

User = get_user_model()


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.

    Validates semester format (enforced for non-Demo runs only).
    Instructor candidates include all staff users plus course instructors.
    """

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "—")] + [("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "—")] + [("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=User.objects.none(),
        required=False,
        empty_label="—",
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    start_date = forms.DateField(
        label="Start date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    end_date = forms.DateField(
        label="End date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        initial=12,
        min_value=1,
        max_value=52,
        widget=forms.NumberInput(attrs={"class": "form-input"}),
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        initial="",
        help_text="Comma-separated week numbers to omit from scheduling",
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        initial=6,
        min_value=0,
        max_value=30,
        widget=forms.NumberInput(attrs={"class": "form-input"}),
    )

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        if course is not None:
            self._build_instructor_queryset()

    def _build_instructor_queryset(self):
        """
        Build instructor candidate queryset: all staff users plus
        all instructors of this course. The current assigned instructor,
        if any, is always included.
        """
        qs = User.objects.filter(is_staff=True)
        # Add course instructors who may not have the staff flag
        course_instructor_ids = (
            self.course.course_users.filter(is_instructor=True)
            .values_list("user_id", flat=True)
        )
        qs = qs | User.objects.filter(id__in=course_instructor_ids)
        qs = qs.distinct().order_by("username")
        self.fields["instructor"].queryset = qs

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester", "") or ""
        status = cleaned.get("status", "active")

        # Demo runs are exempt from semester format validation
        if status != "demo" and semester.strip():
            if not SEMESTER_RE.match(semester.strip()):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )

        # Validate end_date is after start_date
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if start and end and end <= start:
            self.add_error("end_date", "End date must be after start date.")

        return cleaned

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks", "") or ""
        raw = raw.strip()
        if not raw:
            return []
        try:
            weeks = [int(w.strip()) for w in raw.split(",") if w.strip()]
            return sorted(set(weeks))
        except ValueError:
            self.add_error("excluded_weeks", "Enter comma-separated week numbers.")
            return []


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
