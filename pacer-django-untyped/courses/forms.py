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


class UsernameChoiceField(forms.ModelChoiceField):
    """Instructor select whose options show the candidate's username."""

    def label_from_instance(self, obj):
        return obj.username


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field.
    Instructor candidates are every staff user plus every instructor
    of the course (and the currently assigned instructor, if any).
    """

    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Comma-separated week numbers to omit from scheduling",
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
            "test_date_count",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        field_classes = {
            "instructor": UsernameChoiceField,
        }

    def __init__(self, course, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        user_model = get_user_model()
        candidates = user_model.objects.filter(
            Q(is_staff=True)
            | Q(is_superuser=True)
            | Q(course_users__course=course, course_users__is_instructor=True)
        )
        if self.instance.pk and self.instance.instructor_id:
            candidates = candidates | user_model.objects.filter(
                pk=self.instance.instructor_id
            )
        self.fields["instructor"].queryset = candidates.distinct().order_by("username")

        if self.instance.pk and isinstance(self.instance.excluded_weeks, list):
            self.initial.setdefault(
                "excluded_weeks",
                ", ".join(str(w) for w in self.instance.excluded_weeks),
            )

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks", "").strip()
        if not raw:
            return []
        weeks = []
        for part in raw.replace(";", ",").split(","):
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
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")
        if (
            semester
            and status != CourseRun.Status.DEMO
            and not SEMESTER_PATTERN.match(semester)
        ):
            self.add_error("semester", SEMESTER_FORMAT_ERROR)
        return cleaned_data

    def save(self, commit=True):
        run = super().save(commit=False)
        run.course = self.course
        run.excluded_weeks = self.cleaned_data.get("excluded_weeks") or []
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
