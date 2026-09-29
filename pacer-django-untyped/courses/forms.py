"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms

from accounts.models import User

from .models import CourseRun, CourseUser

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run.

    The run's course is fixed by the view and is not a form field.
    """

    instructor = forms.ModelChoiceField(
        label="Instructor",
        required=False,
        queryset=None,
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        help_text="Comma-separated week numbers to omit from scheduling (e.g. 3, 7). Leave empty for none.",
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
        instance = kwargs.get("instance")
        initial = dict(kwargs.get("initial") or {})
        if instance is not None and instance.pk:
            run_excluded = instance.excluded_weeks or []
            initial.setdefault(
                "excluded_weeks", ", ".join(str(week) for week in run_excluded)
            )
        else:
            initial.setdefault("excluded_weeks", "")
        if (instance is None or not instance.pk) and "status" not in initial:
            initial["status"] = CourseRun.Status.ACTIVE
        kwargs["initial"] = initial
        super().__init__(*args, **kwargs)

        if course is not None:
            staff_ids = set(User.objects.filter(is_staff=True).values_list("id", flat=True))
            course_instructor_ids = set(
                CourseUser.objects.filter(course=course, is_instructor=True)
                .values_list("user_id", flat=True)
            )
            if self.instance.pk and self.instance.instructor_id:
                course_instructor_ids.add(self.instance.instructor_id)
            self.fields["instructor"].queryset = User.objects.filter(
                id__in=staff_ids | course_instructor_ids
            ).order_by("username")

    def clean(self):
        cleaned = super().clean()
        semester = (cleaned.get("semester") or "").strip()
        cleaned["semester"] = semester
        status = str(cleaned.get("status") or "")
        if semester and status != "demo" and not SEMESTER_PATTERN.fullmatch(semester):
            self.add_error("semester", SEMESTER_ERROR)
        return cleaned

    def clean_excluded_weeks(self):
        raw = (self.cleaned_data.get("excluded_weeks") or "").strip()
        if not raw:
            return []
        weeks = []
        for part in re.split(r"[,\s]+", raw):
            if not part:
                continue
            try:
                value = int(part)
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be a comma-separated list of week numbers."
                ) from None
            weeks.append(value)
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
