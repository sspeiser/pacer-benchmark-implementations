"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms
from django.conf import settings

from .models import CourseRun, CourseUser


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
    Form for creating and editing course runs.

    The course is fixed by the page's URL context and is not a form field.
    Instructor candidates include staff users and course instructors.
    Semester format is validated unless status is Demo.
    """

    SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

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
            "title": forms.TextInput(attrs={"maxlength": 255}),
            "semester": forms.TextInput(),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"min": 1}),
            "excluded_weeks": forms.TextInput(),
            "test_date_count": forms.NumberInput(attrs={"min": 0}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course or None

        if self.course:
            self._populate_instructor_choices()

        # Set defaults
        if "status" not in self.initial or not self.initial["status"]:
            self.fields["status"].initial = CourseRun.Status.ACTIVE
        if "weeks" not in self.initial or not self.initial["weeks"]:
            self.fields["weeks"].initial = 12
        if "test_date_count" not in self.initial or not self.initial["test_date_count"]:
            self.fields["test_date_count"].initial = 6

    def _populate_instructor_choices(self):
        """
        Populate instructor field with staff users + course instructors.
        
        Requirement 6: candidates = every staff user + every instructor of the course.
        The run's currently assigned instructor is always among the options.
        """
        from django.contrib.auth import get_user_model

        User = get_user_model()

        # Start with staff users
        candidates = User.objects.filter(is_staff=True)

        # Add course instructors
        if self.course:
            course_instructors = CourseUser.objects.filter(
                course=self.course, is_instructor=True
            ).values_list("user_id", flat=True)
            candidates = candidates | User.objects.filter(pk__in=course_instructors)

        # If editing and there's a current instructor not in the list, add them
        if self.instance.pk and self.instance.instructor_id:
            candidates = candidates | User.objects.filter(pk=self.instance.instructor_id)

        candidates = candidates.distinct().order_by("username")

        self.fields["instructor"].queryset = candidates
        # Set blank option
        self.fields["instructor"].empty_label = "— No instructor —"

    def clean_excluded_weeks(self):
        """
        Handle excluded_weeks - convert empty string to default list.
        """
        value = self.cleaned_data.get("excluded_weeks", "").strip() if self.cleaned_data.get("excluded_weeks") else ""
        
        # If empty, return the default
        if not value:
            return []
        
        try:
            import json
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return []

    def clean_semester(self):
        """
        Validate semester format unless status is Demo.
        
        Requirement 7: Demo runs are exempt from semester format validation.
        """
        semester = self.cleaned_data.get("semester", "").strip()

        # If semester is empty, allow it (optional field)
        if not semester:
            return semester

        # Get status value - check cleaned_data first, then fall back to raw data
        status = self.cleaned_data.get("status")
        if status is None:
            status = self.data.get("status")

        # Demo status allows any semester format
        if status == CourseRun.Status.DEMO:
            return semester

        # Validate format: YYYY-SS or YYYY-WS
        if not self.SEMESTER_PATTERN.match(semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )

        return semester
