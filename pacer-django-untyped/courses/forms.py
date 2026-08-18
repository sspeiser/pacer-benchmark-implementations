"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from .models import CourseRun, CourseUser

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field.
    The semester format rule is enforced for every status except Demo,
    which may carry a free-form (or missing) semester.
    """

    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Week numbers to omit from scheduling, comma-separated (e.g., 3, 7)",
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

    def __init__(self, *args, course = None, course_run = None, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["instructor"].required = False
        self.fields["study_program"].required = False
        self.fields["course_level"].required = False

        candidates = {}
        if course is not None:
            for course_user in CourseUser.objects.filter(
                course=course, is_instructor=True
            ).select_related("user"):
                candidates[course_user.user_id] = True
            for user in get_user_model().objects.filter(is_staff=True):
                candidates[user.id] = True
        # The run's currently assigned instructor is always among the options.
        if course_run is not None and course_run.instructor_id is not None:
            candidates[course_run.instructor_id] = True
        self.fields["instructor"].queryset = (
            get_user_model()
            .objects.filter(id__in=list(candidates))
            .order_by("username")
        )

        if self.instance is not None and self.instance.pk:
            excluded = self.instance.excluded_weeks or []
            self.initial["excluded_weeks"] = ", ".join(
                str(week) for week in excluded
            )

    def clean(self):
        cleaned_data = super().clean()

        status = cleaned_data.get("status")
        semester = (cleaned_data.get("semester") or "").strip()
        # An empty semester is the "Needs review" state (pre-existing runs
        # migrate without one); a value that is present must match the
        # format for every status except Demo.
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_RE.match(semester)
        ):
            raise ValidationError(
                {"semester": "Semester must look like 2026-WS or 2026-SS."}
            )
        return cleaned_data

    def clean_excluded_weeks(self):
        raw = (self.cleaned_data.get("excluded_weeks") or "").strip()
        if raw in ("", "[]"):
            return []
        weeks = []
        for part in re.split(r"[,\s]+", raw):
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise ValidationError(
                    "Excluded weeks must be week numbers, comma-separated (e.g., 3, 7)."
                ) from None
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
