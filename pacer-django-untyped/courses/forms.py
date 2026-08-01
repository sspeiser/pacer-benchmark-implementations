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

User = get_user_model()

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

STUDY_PROGRAM_CHOICES = [("BIF", "BIF"), ("BWI", "BWI")]
COURSE_LEVEL_CHOICES = [("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")]
STATUS_CHOICES = [("active", "Active"), ("completed", "Completed"), ("demo", "Demo")]


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field. The
    instructor candidates are every staff user together with every instructor
    of the course, plus the run's currently assigned instructor.
    """

    study_program = forms.ChoiceField(choices=STUDY_PROGRAM_CHOICES, required=False)
    course_level = forms.ChoiceField(choices=COURSE_LEVEL_CHOICES, required=False)
    status = forms.ChoiceField(choices=STATUS_CHOICES, initial="active", required=False)
    weeks = forms.IntegerField(required=False, initial=12, min_value=1)
    test_date_count = forms.IntegerField(required=False, initial=6, min_value=1)
    excluded_weeks = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 1, 7, 15"}),
        help_text="Comma-separated week numbers to omit from scheduling.",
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
        super().__init__(*args, **kwargs)

        instructor_qs = User.objects.filter(
            Q(is_staff=True)
            | Q(course_users__course=course, course_users__is_instructor=True)
        )
        if self.instance and self.instance.instructor_id:
            instructor_qs = instructor_qs | User.objects.filter(
                pk=self.instance.instructor_id
            )
        self.fields["instructor"].queryset = instructor_qs.distinct()
        self.fields["instructor"].required = False

        if self.instance and self.instance.pk:
            excluded = self.instance.excluded_weeks or []
            self.initial["excluded_weeks"] = ", ".join(str(week) for week in excluded)

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks")
        if not raw:
            return []
        raw = str(raw).strip()
        if raw in ("[]", "{}"):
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
                    "Excluded weeks must be comma-separated integers."
                ) from None
        return weeks

    def clean_weeks(self):
        weeks = self.cleaned_data.get("weeks")
        if weeks is None:
            return 12
        return weeks

    def clean_test_date_count(self):
        count = self.cleaned_data.get("test_date_count")
        if count is None:
            return 6
        return count

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get("status"):
            cleaned_data["status"] = "active"
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")
        if semester and status != "demo" and not SEMESTER_RE.fullmatch(semester):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )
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
