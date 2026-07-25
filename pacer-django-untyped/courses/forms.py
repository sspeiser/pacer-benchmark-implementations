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

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run's identity, status and schedule.

    The instructor select offers every staff user together with every
    instructor of the course, plus the run's currently assigned instructor
    (if any) so it's never dropped from the options on edit.

    A Demo run is exempt from the semester format rule.
    """

    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Comma-separated week numbers to exclude, e.g. 3, 7",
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
        self.course = course
        super().__init__(*args, **kwargs)
        if course is not None:
            self.fields["instructor"].queryset = self._instructor_queryset(
                course, self.instance.instructor_id
            )
        self.initial["excluded_weeks"] = ", ".join(
            str(week) for week in (self.instance.excluded_weeks or [])
        )

    @staticmethod
    def _instructor_queryset(course, current_instructor_id):
        user_model = get_user_model()
        instructor_ids = list(
            CourseUser.objects.filter(
                course=course, is_instructor=True
            ).values_list("user_id", flat=True)
        )
        query = Q(is_staff=True) | Q(id__in=instructor_ids)
        if current_instructor_id:
            query |= Q(id=current_instructor_id)
        return user_model.objects.filter(query).distinct().order_by("username")

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks", "")
        weeks = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be a comma-separated list of numbers."
                ) from None
        return weeks

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status")
        semester = cleaned_data.get("semester", "")

        # A blank semester is a valid "needs review" state at any status.
        # Only a non-blank value is held to the format rule, and only
        # outside Demo status (Requirement 7).
        if semester and status != CourseRun.Status.DEMO and not SEMESTER_RE.fullmatch(semester):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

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
