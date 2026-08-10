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
SEMESTER_FORMAT_ERROR = "Semester must look like 2026-WS or 2026-SS."

STUDY_PROGRAM_CHOICES = [
    ("BIF", "BIF"),
    ("BWI", "BWI"),
]

COURSE_LEVEL_CHOICES = [
    ("PRO-1", "PRO-1"),
    ("PRO-2", "PRO-2"),
]


class InstructorChoiceField(forms.ModelChoiceField):
    """Instructor select showing each candidate by username."""

    def label_from_instance(self, obj):
        return obj.username


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field.
    The semester format is enforced unless the run's status is Demo.
    """

    semester = forms.CharField(label="Semester", required=False, max_length=100)
    study_program = forms.ChoiceField(
        label="Study program",
        required=False,
        choices=[("", "---------"), *STUDY_PROGRAM_CHOICES],
    )
    course_level = forms.ChoiceField(
        label="Course level",
        required=False,
        choices=[("", "---------"), *COURSE_LEVEL_CHOICES],
    )
    instructor = InstructorChoiceField(
        label="Instructor", required=False, queryset=None
    )
    status = forms.ChoiceField(
        label="Status",
        choices=CourseRun.Status.choices,
        initial=CourseRun.Status.ACTIVE,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Week numbers to omit from scheduling, separated by commas",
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
        self.course = course
        # Candidates: every staff user plus every instructor of the course,
        # and always the run's currently assigned instructor.
        candidates = Q(is_staff=True) | Q(
            course_users__course=course, course_users__is_instructor=True
        )
        if self.instance.pk and self.instance.instructor_id:
            candidates |= Q(pk=self.instance.instructor_id)
        self.fields["instructor"].queryset = (
            get_user_model().objects.filter(candidates).distinct().order_by("username")
        )
        if self.instance.pk:
            self.initial["excluded_weeks"] = ", ".join(
                str(week) for week in (self.instance.excluded_weeks or [])
            )

    def clean_excluded_weeks(self):
        raw = (self.cleaned_data.get("excluded_weeks") or "").strip()
        if not raw:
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
                    "Enter week numbers separated by commas."
                ) from None
        return weeks

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status")
        semester = (cleaned_data.get("semester") or "").strip()
        cleaned_data["semester"] = semester
        if (
            semester
            and status != CourseRun.Status.DEMO
            and not SEMESTER_PATTERN.match(semester)
        ):
            self.add_error("semester", SEMESTER_FORMAT_ERROR)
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
