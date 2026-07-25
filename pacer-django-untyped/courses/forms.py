"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re

from django import forms
from django.db.models import Q

from .models import CourseRun

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run.

    The run's course is fixed by the page and is not a form field. The
    instructor select offers every staff user together with every instructor
    of the course. The semester must match the required format unless the run's
    status is Demo.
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

        self.fields["study_program"].required = False
        self.fields["course_level"].required = False
        self.fields["semester"].required = False
        self.fields["instructor"].required = False
        self.fields["excluded_weeks"].required = False
        self.fields["weeks"].required = False
        self.fields["test_date_count"].required = False

        from accounts.models import User

        candidates = User.objects.filter(
            Q(is_staff=True)
            | Q(course_users__course=course, course_users__is_instructor=True)
        ).distinct()
        # The currently assigned instructor is always an option.
        if self.instance and self.instance.pk and self.instance.instructor_id:
            candidates = User.objects.filter(
                Q(pk=self.instance.instructor_id)
                | Q(is_staff=True)
                | Q(course_users__course=course, course_users__is_instructor=True)
            ).distinct()
        self.fields["instructor"].queryset = candidates.order_by("username")
        self.fields["instructor"].label_from_instance = lambda user: user.username

    def clean_semester(self):
        return self.cleaned_data.get("semester", "").strip()

    def clean_weeks(self):
        return self.cleaned_data.get("weeks") or 12

    def clean_test_date_count(self):
        return self.cleaned_data.get("test_date_count") or 6

    def clean_excluded_weeks(self):
        return self.cleaned_data.get("excluded_weeks") or []

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("status")
        semester = cleaned.get("semester", "")
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )
        return cleaned

    def save(self, commit=True):
        run = super().save(commit=False)
        if self.course is not None:
            run.course = self.course
        if commit:
            run.save()
        return run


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
