"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import CourseRun


class CourseRunForm(forms.ModelForm):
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
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }
        labels = {"test_date_count": "Test date count"}

    def __init__(self, *args, course, **kwargs):
        super().__init__(*args, **kwargs)
        user_model = get_user_model()
        candidates = user_model.objects.filter(
            Q(is_staff=True)
            | Q(course_users__course=course, course_users__is_instructor=True)
        )
        if self.instance.instructor_id:
            candidates = candidates | user_model.objects.filter(
                pk=self.instance.instructor_id
            )
        self.fields["instructor"].queryset = candidates.distinct().order_by("username")
        self.fields["semester"].required = False
        self.fields["study_program"].required = False
        self.fields["course_level"].required = False
        self.fields["instructor"].required = False

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")
        if status != CourseRun.Status.DEMO and not re.fullmatch(
            r"\d{4}-(SS|WS)", semester or ""
        ):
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
