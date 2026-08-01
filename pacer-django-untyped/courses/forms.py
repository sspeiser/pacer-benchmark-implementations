"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms

from .models import CourseRun

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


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
    """Form for creating and editing a course run."""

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
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(),
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        if course:
            self.fields["instructor"].queryset = self._build_instructor_queryset(course)
        # Default values
        if "weeks" not in self.initial and not self.instance.pk:
            self.fields["weeks"].initial = 12
        if "excluded_weeks" not in self.initial and not self.instance.pk:
            self.fields["excluded_weeks"].initial = []
        if "test_date_count" not in self.initial and not self.instance.pk:
            self.fields["test_date_count"].initial = 6
        if "status" not in self.initial and not self.instance.pk:
            self.fields["status"].initial = CourseRun.Status.ACTIVE

    def _build_instructor_queryset(self, course):
        """
        Build queryset of eligible instructors: staff users union with
        course instructors.
        """
        from django.contrib.auth import get_user_model

        user_model = get_user_model()
        # Staff users
        staff_qs = user_model.objects.filter(is_staff=True)
        # Course instructors (may not have staff role)
        instructor_qs = user_model.objects.filter(
            course_users__course=course,
            course_users__is_instructor=True,
        )
        return (staff_qs | instructor_qs).distinct().order_by("username")

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "")
        status = cleaned_data.get("status", CourseRun.Status.ACTIVE)

        # Demo runs are exempt from semester format validation
        if semester and status != CourseRun.Status.DEMO and not SEMESTER_RE.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )

        return cleaned_data
