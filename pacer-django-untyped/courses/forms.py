"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


def build_instructor_candidates(course, assigned_instructor_id=None):
    """
    Candidates for a run's assigned instructor:
    every staff user of the application together with every instructor
    of the course. The run's currently assigned instructor is always
    included, even if they are neither.
    """
    user_model = get_user_model()
    candidates = user_model.objects.filter(is_staff=True) | user_model.objects.filter(
        course_users__course=course, course_users__is_instructor=True
    )
    if assigned_instructor_id is not None:
        candidates = candidates | user_model.objects.filter(id=assigned_instructor_id)
    return candidates.distinct().order_by("username")


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run's identity and scheduling.

    The run's course is fixed by the page and is not a form field.
    Identity attributes may be left unset (shown as "Needs review" in the
    list); the semester format rule is enforced for every status except Demo.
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

    def __init__(self, *args, instructor_qs=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].label = "Title"
        self.fields["semester"].label = "Semester"
        self.fields["semester"].required = False
        self.fields["semester"].initial = ""
        self.fields["semester"].help_text = (
            "Four-digit year, hyphen, then SS or WS (e.g., 2026-WS). "
            "May be left empty; free-form for Demo runs."
        )
        self.fields["study_program"].label = "Study program"
        self.fields["study_program"].required = False
        self.fields["course_level"].label = "Course level"
        self.fields["course_level"].required = False
        self.fields["instructor"].label = "Instructor"
        self.fields["instructor"].required = False
        if instructor_qs is not None:
            self.fields["instructor"].queryset = instructor_qs
        self.fields["status"].label = "Status"
        self.fields["weeks"].label = "Weeks"
        self.fields["excluded_weeks"].label = "Excluded weeks"
        self.fields["excluded_weeks"].required = False
        self.fields["excluded_weeks"].help_text = (
            "Comma-separated week numbers to omit from scheduling (e.g., 3, 7)"
        )
        self.fields["test_date_count"].label = "Test date count"

    def clean(self):
        cleaned_data = super().clean()

        status = cleaned_data.get("status")
        semester = (cleaned_data.get("semester") or "").strip()
        if (
            semester
            and not SEMESTER_PATTERN.match(semester)
            and status != CourseRun.Status.DEMO
        ):
            self.add_error("semester", SEMESTER_ERROR)

        return cleaned_data

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks")
        if raw is None:
            return []
        if isinstance(raw, (list, tuple)):
            weeks = []
            for item in raw:
                try:
                    weeks.append(int(item))
                except (TypeError, ValueError):
                    continue
            return weeks
        return [int(part) for part in re.findall(r"\d+", str(raw))]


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
