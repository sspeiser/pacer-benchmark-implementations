"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms
from django.core.exceptions import ValidationError

from .models import CourseRun

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run.
    """

    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 3, 7"}),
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

    def __init__(self, *args, instructor_candidates=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].widget.attrs["placeholder"] = "e.g. 2026-WS_BIF_PRO-1"
        self.fields["semester"].widget.attrs["placeholder"] = "e.g. 2026-WS"
        for name in ("semester", "study_program", "course_level", "instructor"):
            self.fields[name].required = False
            if name in ("study_program", "course_level", "instructor"):
                self.fields[name].blank = True
        self.fields["instructor"].label_from_instance = lambda user: user.username
        self.fields["instructor"].empty_label = "—"
        self.fields["study_program"].empty_label = "—"
        self.fields["course_level"].empty_label = "—"
        if instructor_candidates is not None:
            self.fields["instructor"].queryset = instructor_candidates

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks") or ""
        parts = [p.strip() for p in re.split(r"[,\s]+", raw) if p.strip()]
        weeks = []
        for part in parts:
            try:
                weeks.append(int(part))
            except ValueError:
                raise ValidationError(
                    "Excluded weeks must be week numbers (e.g. 3, 7)."
                ) from None
        return weeks

    def clean(self):
        cleaned = super().clean()
        semester = (cleaned.get("semester") or "").strip()
        status = cleaned.get("status") or CourseRun.Status.ACTIVE
        if semester and status != CourseRun.Status.DEMO and not SEMESTER_RE.match(semester):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )
        cleaned["semester"] = semester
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
