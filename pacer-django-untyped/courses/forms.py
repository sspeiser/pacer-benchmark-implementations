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


class CourseRunForm(forms.Form):
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and not a form field.

    All four identity attributes (semester, study program, course level,
    instructor) may be left empty - a run then shows as "Needs review" in
    the list until completed.

    The semester must look like ``2026-WS`` or ``2026-SS`` for every status
    except Demo, which may use any semester (or none).
    """

    title = forms.CharField(label="Title", max_length=255)
    semester = forms.CharField(
        label="Semester", required=False, max_length=20,
        help_text="Like 2026-WS or 2026-SS (Demo runs may use any form)",
    )
    study_program = forms.ChoiceField(
        label="Study program", required=False, choices=CourseRun.StudyProgram.choices
    )
    course_level = forms.ChoiceField(
        label="Course level", required=False, choices=CourseRun.CourseLevel.choices
    )
    instructor = forms.ModelChoiceField(
        label="Instructor", required=False, queryset=None
    )
    status = forms.ChoiceField(
        label="Status", choices=CourseRun.Status.choices, initial=CourseRun.Status.ACTIVE
    )
    start_date = forms.DateField(
        label="Start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", widget=forms.DateInput(attrs={"type": "date"})
    )
    weeks = forms.IntegerField(label="Weeks", initial=12, min_value=1)
    excluded_weeks = forms.CharField(
        label="Excluded weeks", required=False,
        help_text="Week numbers to omit from scheduling, separated by commas (e.g. 3, 7)",
    )
    test_date_count = forms.IntegerField(label="Test date count", initial=6, min_value=0)

    def __init__(self, course, *args, course_run=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["instructor"].queryset = instructor_candidates(course, course_run)

    def clean(self):
        cleaned_data = super().clean()

        semester = (cleaned_data.get("semester") or "").strip()
        cleaned_data["semester"] = semester or None

        status = cleaned_data.get("status")
        if semester and status != CourseRun.Status.DEMO and not SEMESTER_RE.match(semester):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )

        cleaned_data["excluded_weeks_list"] = parse_excluded_weeks(
            cleaned_data.get("excluded_weeks"), self
        )

        return cleaned_data


def instructor_candidates(course, course_run=None):
    """
    Candidates for a run's assigned instructor:
    every staff user of the application together with every instructor of
    the course. The run's current instructor, if any, is always included.
    """
    user_model = get_user_model()
    candidate_ids = set(
        user_model.objects.filter(Q(is_staff=True) | Q(is_superuser=True))
        .values_list("id", flat=True)
    )
    candidate_ids.update(
        CourseUser.objects.filter(course=course, is_instructor=True)
        .values_list("user_id", flat=True)
    )
    if course_run is not None and course_run.instructor_id:
        candidate_ids.add(course_run.instructor_id)
    return user_model.objects.filter(id__in=candidate_ids).order_by("username")


def parse_excluded_weeks(raw, form):
    """Parse the comma-separated excluded-weeks field into a list of ints."""
    weeks = []
    for part in re.split(r"[,\s]+", (raw or "").strip()):
        if not part:
            continue
        try:
            weeks.append(int(part))
        except ValueError:
            form.add_error(
                "excluded_weeks",
                "Enter week numbers separated by commas, e.g. 3, 7.",
            )
            break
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
