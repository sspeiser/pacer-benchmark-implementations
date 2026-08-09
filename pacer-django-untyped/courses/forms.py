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


class ExcludedWeeksField(forms.Field):
    """
    Form field for the excluded_weeks JSON list, edited as comma-separated
    week numbers (e.g. "1, 7, 15") and always normalized to a list.
    """

    def to_python(self, value):
        if value is None or not str(value).strip():
            return []
        parts = [part.strip() for part in str(value).split(",") if part.strip()]
        try:
            return [int(part) for part in parts]
        except ValueError:
            raise forms.ValidationError(
                "Enter week numbers separated by commas, e.g. 1, 7, 15."
            ) from None

    def prepare_value(self, value):
        if isinstance(value, list):
            return ", ".join(str(item) for item in value)
        return value


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run's identity and scheduling attributes.

    The run's course is fixed by the page's course and is not part of the form.
    The semester format rule (four digits, hyphen, then SS or WS) is waived
    for Demo runs.
    """

    excluded_weeks = ExcludedWeeksField(
        label="Excluded weeks",
        required=False,
        help_text="Week numbers to omit from scheduling, e.g. 1, 7, 15",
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
            "excluded_weeks": forms.TextInput(
                attrs={"placeholder": "e.g. 1, 7, 15 (comma separated)"}
            ),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        # Identity attributes are optional: an unset one is surfaced as
        # "Needs review" in the list, never rejected.
        for field_name in ("semester", "study_program", "course_level", "instructor"):
            self.fields[field_name].required = False

        # Instructor candidates: every staff user plus every instructor of
        # the course (a course without staff instructors can still be
        # supervised, and staff users may be assigned without being course
        # instructors). The run's current instructor, if any, stays selectable.
        instructor_q = Q(is_staff=True) | Q(
            course_users__course=course,
            course_users__is_instructor=True,
        )
        if self.instance and self.instance.instructor_id:
            instructor_q |= Q(id=self.instance.instructor_id)
        self.fields["instructor"].queryset = (
            get_user_model().objects.filter(instructor_q).distinct()
        )

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "")
        status = cleaned_data.get("status")
        if (
            semester
            and status != CourseRun.Status.DEMO
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )
        return cleaned_data

    def clean_excluded_weeks(self):
        excluded = self.cleaned_data.get("excluded_weeks")
        return excluded or []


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
