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

SEMESTER_REGEX = re.compile(r"^\d{4}-(SS|WS)$")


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
    Form for creating and editing a course run.

    The run's course is fixed by the page's course, so it is not a field.
    The instructor candidates are every staff user together with every
    instructor of the course (plus the run's current instructor, if any).
    """

    weeks = forms.IntegerField(
        required=False,
        min_value=1,
        initial=12,
        help_text="Number of weeks in this course run (default: 12)",
    )
    excluded_weeks = forms.CharField(
        required=False,
        help_text="Comma-separated week numbers to omit from scheduling, e.g. 3, 7",
    )
    test_date_count = forms.IntegerField(
        required=False,
        min_value=1,
        initial=6,
        help_text="Number of test dates in this course run (default: 6)",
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
            "semester": forms.TextInput(attrs={"placeholder": "e.g. 2026-WS"}),
        }

    def __init__(self, *args, **kwargs):
        course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        # Identity attributes are optional (missing ones are flagged Needs review)
        self.fields["semester"].required = False
        self.fields["instructor"].required = False
        self.fields["instructor"].empty_label = ""
        self.fields["instructor"].label_from_instance = lambda obj: obj.username

        if self.instance.pk and self.instance.excluded_weeks:
            self.initial["excluded_weeks"] = ", ".join(
                str(week) for week in self.instance.excluded_weeks
            )
        elif self.instance.pk:
            # Django would otherwise pre-fill the field with the raw JSON
            # value ("[]"), which would not survive round-tripping.
            self.initial["excluded_weeks"] = ""

        self.fields["instructor"].queryset = self._instructor_candidates(course)

    def _instructor_candidates(self, course):
        """
        Every staff user of the application together with every instructor of
        the course; the run's currently assigned instructor is always included.
        """
        query = Q(is_staff=True) | Q(is_superuser=True)
        if course is not None:
            query |= Q(course_users__course=course, course_users__is_instructor=True)
        if self.instance.pk and self.instance.instructor_id:
            query |= Q(pk=self.instance.instructor_id)
        return (
            get_user_model().objects.filter(query).distinct().order_by("username")
        )

    def clean_weeks(self):
        """Default to 12 weeks when left blank."""
        return self.cleaned_data.get("weeks") or 12

    def clean_test_date_count(self):
        """Default to 6 test dates when left blank."""
        return self.cleaned_data.get("test_date_count") or 6

    def clean_excluded_weeks(self):
        """Parse a comma-separated list of week numbers into a list."""
        raw = self.cleaned_data.get("excluded_weeks", "").strip()
        if not raw or raw == "[]":
            return []
        weeks = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be comma-separated numbers, e.g. 3, 7."
                ) from None
        return weeks
