"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, CourseUser

User = get_user_model()

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_MESSAGE = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run.

    The run's course is fixed by the page and is not a form field.
    The semester must look like 2026-WS or 2026-SS, except for runs with
    status *Demo*, which may carry any semester (or none).
    """

    excluded_weeks = forms.CharField(
        label="Excluded weeks (comma-separated week numbers)",
        required=False,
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

    def __init__(self, course, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["semester"].required = False
        self.fields["semester"].help_text = (
            "Four-digit year, hyphen, then SS (summer) or WS (winter), "
            "e.g. 2026-WS"
        )

        field = self.fields["instructor"]
        user_ids = set(
            User.objects.filter(is_staff=True).values_list("id", flat=True)
        )
        if course is not None:
            user_ids.update(
                CourseUser.objects.filter(
                    course=course, is_instructor=True
                ).values_list("user_id", flat=True)
            )
        if self.instance.instructor_id:
            user_ids.add(self.instance.instructor_id)
        field.queryset = User.objects.filter(id__in=user_ids).order_by("username")

        if self.instance.pk:
            weeks = self.instance.excluded_weeks or []
            self.fields["excluded_weeks"].initial = ", ".join(
                str(week) for week in weeks
            )

    def clean(self):
        cleaned = super().clean()
        semester = (cleaned.get("semester") or "").strip()
        status = cleaned.get("status") or "active"
        if status != "demo" and semester and not SEMESTER_RE.match(semester):
            self.add_error("semester", SEMESTER_MESSAGE)
        cleaned["semester"] = semester
        return cleaned

    def clean_excluded_weeks(self):
        value = (self.cleaned_data.get("excluded_weeks") or "").strip()
        if not value:
            return []
        weeks = []
        for part in value.replace(";", ",").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError("Excluded weeks must be week numbers.") from None
        return weeks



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
