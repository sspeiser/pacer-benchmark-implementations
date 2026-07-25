"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import CourseRun, CourseUser

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run's identity and scheduling.

    The instructor candidates are every staff user of the application together
    with every instructor of the course. Semester format is enforced for every
    status except Demo.
    """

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
        self.course = course

        user_model = get_user_model()
        instructor_ids = list(
            CourseUser.objects.filter(
                course=course, is_instructor=True
            ).values_list("user_id", flat=True)
        )
        candidate_filter = Q(is_staff=True) | Q(id__in=instructor_ids)
        # Always keep the currently assigned instructor among the options.
        if self.instance and self.instance.instructor_id:
            candidate_filter |= Q(id=self.instance.instructor_id)
        self.fields["instructor"].queryset = (
            user_model.objects.filter(candidate_filter).distinct().order_by("username")
        )
        self.fields["instructor"].required = False

        self.fields["weeks"].required = False
        self.fields["excluded_weeks"].required = False
        self.fields["test_date_count"].required = False

    def clean_weeks(self):
        return self.cleaned_data.get("weeks") or 12

    def clean_test_date_count(self):
        return self.cleaned_data.get("test_date_count") or 6

    def clean_excluded_weeks(self):
        return self.cleaned_data.get("excluded_weeks") or []

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("status")
        semester = (cleaned.get("semester") or "").strip()
        # Demo runs are exempt from the semester format rule. An unset semester
        # is allowed for any status (it stays "Needs review"); only a non-empty
        # value in the wrong format is rejected.
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_PATTERN.match(semester)
        ):
            self.add_error("semester", SEMESTER_ERROR)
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
