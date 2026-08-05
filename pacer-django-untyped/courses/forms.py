"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



from django import forms
from django.contrib.auth import get_user_model
from django.db import models
import re

from .models import CourseRun, CourseUser


class CourseRunForm(forms.ModelForm):
    class Meta:
        model = CourseRun
        fields = ["title", "semester", "study_program", "course_level", "instructor", "status", "start_date", "end_date", "weeks", "excluded_weeks", "test_date_count"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "excluded_weeks": forms.TextInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        user_model = get_user_model()
        instructor_ids = CourseUser.objects.filter(
            course=course, is_instructor=True
        ).values_list("user_id", flat=True)
        self.fields["instructor"].queryset = user_model.objects.filter(
            models.Q(is_staff=True) | models.Q(id__in=instructor_ids)
        ).distinct().order_by("username")
        self.fields["instructor"].label = "Instructor"
        self.fields["instructor"].required = False
        self.fields["semester"].required = False

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester")
        status = cleaned.get("status")
        if status != CourseRun.Status.DEMO and (not semester or not re.fullmatch(r"\d{4}-(SS|WS)", semester)):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")
        return cleaned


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
