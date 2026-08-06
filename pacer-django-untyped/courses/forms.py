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

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run's identity and schedule.

    The instructor candidates are every staff user together with every
    instructor of the course. The semester format is enforced for every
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

        self.fields["semester"].required = False
        self.fields["study_program"].required = False
        self.fields["course_level"].required = False
        self.fields["instructor"].required = False
        self.fields["status"].required = False
        self.fields["weeks"].required = False
        self.fields["excluded_weeks"].required = False
        self.fields["test_date_count"].required = False

        user_model = get_user_model()
        candidates = Q(is_staff=True)
        if course is not None:
            candidates |= Q(
                course_users__course=course, course_users__is_instructor=True
            )
        if self.instance and self.instance.instructor_id:
            candidates |= Q(pk=self.instance.instructor_id)
        self.fields["instructor"].queryset = (
            user_model.objects.filter(candidates).distinct().order_by("username")
        )
        self.fields["instructor"].label_from_instance = lambda user: user.username

    def clean(self):
        cleaned = super().clean()

        status = cleaned.get("status") or CourseRun.Status.ACTIVE
        cleaned["status"] = status

        semester = (cleaned.get("semester") or "").strip()
        cleaned["semester"] = semester
        # An unset semester is "Needs review", not a format violation. Only a
        # non-empty semester must match the format, and only when not a Demo run.
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_PATTERN.match(semester)
        ):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )

        if cleaned.get("weeks") in (None, ""):
            cleaned["weeks"] = 12
        if cleaned.get("test_date_count") in (None, ""):
            cleaned["test_date_count"] = 6
        if cleaned.get("excluded_weeks") in (None, ""):
            cleaned["excluded_weeks"] = []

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


class AddTestRegistrationForm(forms.Form):
    """
    Form for adding participant registration (walk-in) to current test date.
    
    Allows instructor on a record-results page to add walk-ins or change which
    test an existing registration is for. Supports defaulting via next-test logic,
duplicate detection, and grade-safe modification without score changes.

    user = forms.ModelChoiceField(
        queryset=None,
        required=True,
        label="Participant",
    )

    def __init__(self, *args, **kwargs):
        self.course_run_id = kwargs.pop("course_run_id", None)
        super().__init__(*args, **kwargs)

    def get_next_test_title_for_user(self, user):
        # Tests will be populated in clean() from the course's tests list

EOF

    def _user_result_status(self, user):
        """Return a set of test titles from (attended=False) or passed. None if has no result record."""

    return ""  # All done? Or next-available-test for THIS enrollment path only in context where they're NOT yet fully registered across runs but here we'd want just current course_run tests available


# I can't append with cat directly since forms.py isn't valid Python right now. Need to make sure syntax is correct, so instead of partial completion let me write new complete form methods carefully into file using proper edit operations by matching text:
