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
    """
    Create/edit form for a course run.

    The run's course is fixed by the page the form is rendered on, so it is
    not a form field. The instructor field offers every staff user together
    with every instructor of the course (plus the run's current instructor).
    """

    excluded_weeks = forms.CharField(
        required=False,
        help_text="Comma-separated week numbers to omit from scheduling (e.g. 1, 7, 15)",
    )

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

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        user_model = get_user_model()
        candidates = user_model.objects.filter(Q(is_staff=True) | Q(is_superuser=True))
        candidates = candidates | user_model.objects.filter(
            course_users__course=course, course_users__is_instructor=True
        )
        if self.instance.pk and self.instance.instructor_id:
            candidates = candidates | user_model.objects.filter(
                pk=self.instance.instructor_id
            )
        self.fields["instructor"].queryset = candidates.distinct()
        if self.instance.pk:
            self.initial["excluded_weeks"] = ", ".join(
                str(week) for week in (self.instance.excluded_weeks or [])
            )

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks") or ""
        parts = [part.strip() for part in raw.split(",") if part.strip()]
        week_numbers = []
        for part in parts:
            try:
                week_numbers.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be comma-separated week numbers."
                ) from None
        return week_numbers

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester")
        status = cleaned.get("status")
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")
        return cleaned
