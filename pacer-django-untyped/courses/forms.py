"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from .models import Course, CourseRun, CourseUser

User = get_user_model()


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

    Handles identity-bearing attributes: semester, study_program,
    course_level, instructor, and status.

    Uses explicit HTML name attributes as mandated by specification.
    Semester validation follows regex pattern \\d\\{4\\}-(SS|WS)\\$
    with exemption for 'Demo' status.
    """

    # Semester format regex: YYYY-(SS|WS)
    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(
            attrs={"class": "form-input", "placeholder": 'e.g., "Spring 2026"'}
        ),
    )
    start_date = forms.DateField(
        label="Start Date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    end_date = forms.DateField(
        label="End Date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=20,
        required=False,
        widget=forms.TextInput(
            attrs={"class": "form-input", "placeholder": 'e.g., "2024-SS" or "2025-WS"'}
        ),
    )
    study_program = forms.CharField(
        label="Study Program",
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    course_level = forms.ChoiceField(
        label="Course Level",
        choices=[
            ("", "--- Select Level ---"),
            ("Bachelor", "Bachelor"),
            ("Master", "Master"),
            ("PhD", "PhD"),
            ("Certificate", "Certificate"),
            ("Other", "Other"),
        ],
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=User.objects.none(),
        required=False,
        empty_label="--- Select Instructor ---",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=CourseRun.Status.choices,
        required=False,
        initial=CourseRun.Status.ACTIVE,
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def __init__(self, *args, course=None, **kwargs):
        """
        Initialize form with dynamic instructor queryset.

        Instructor candidate pool includes:
        - Staff users (is_staff=True)
        - Course instructors (via CourseUser relationship)
        """
        super().__init__(*args, **kwargs)
        self.course = course

        if course:
            self.fields["instructor"].queryset = self._get_instructor_queryset(course)

    def _get_instructor_queryset(self, course):
        """
        Build instructor candidate queryset: staff users + course instructors.

        Returns:
            QuerySet of User objects eligible to be assigned as instructor
        """
        staff_ids = User.objects.filter(is_staff=True).values_list("id", flat=True)
        course_instructor_ids = CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list("user_id", flat=True)

        return User.objects.filter(
            id__in=list(set(list(staff_ids) + list(course_instructor_ids)))
        ).distinct().order_by("username")

    def clean(self):
        """
        Cross-field validation.

        - Semester must match \\d\\{4\\}-(SS|WS)\\$ pattern unless status is "Demo"
        - End date must be after start date
        """
        cleaned_data = super().clean()

        semester = cleaned_data.get("semester", "").strip()
        status = cleaned_data.get("status", "")

        # Validate semester format (exempted for Demo status)
        if semester and status != CourseRun.Status.DEMO:
            if not self.SEMESTER_PATTERN.match(semester):
                self.add_error(
                    "semester",
                    'Semester must follow the format YYYY-(SS|WS), e.g., "2024-SS" or "2025-WS". '
                    "Exception: Demo status exempts this requirement.",
                )

        # Validate date range
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date and end_date <= start_date:
            self.add_error(
                "end_date",
                "End date must be after start date.",
            )

        return cleaned_data
