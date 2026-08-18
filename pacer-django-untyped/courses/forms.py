"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, CourseUser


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


SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run.

    The run's course is fixed by the page and is not a form field.
    The semester format is enforced for all runs except Demo runs.
    """

    semester = forms.CharField(
        required=False,
        max_length=20,
        label="Semester",
        help_text='e.g., "2026-WS" or "2026-SS" (not enforced for Demo runs)',
    )
    excluded_weeks = forms.CharField(
        required=False,
        label="Excluded weeks",
        help_text="Comma-separated week numbers to omit from scheduling (e.g. 4, 8)",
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

    def __init__(self, *args, course, **kwargs):
        super().__init__(*args, **kwargs)
        instance = kwargs.get("instance")

        if instance is not None and instance.pk:
            weeks = instance.excluded_weeks or []
            excluded_initial = ", ".join(str(week) for week in weeks)
            self.fields["excluded_weeks"].initial = excluded_initial
            if self.initial is None:
                self.initial = {}
            self.initial["excluded_weeks"] = excluded_initial

        candidates = set(
            get_user_model().objects.filter(is_staff=True).values_list("pk", flat=True)
        )
        candidates.update(
            CourseUser.objects.filter(
                course=course, is_instructor=True
            ).values_list("user_id", flat=True)
        )
        if instance is not None and instance.pk and instance.instructor_id:
            candidates.add(instance.instructor_id)

        instructor_users = (
            get_user_model().objects.filter(pk__in=candidates).order_by("username")
        )
        self.fields["instructor"].queryset = instructor_users
        self.fields["instructor"].widget.choices = [
            (user.pk, user.username) for user in instructor_users
        ]
        if instance is not None and instance.pk and instance.instructor_id:
            self.fields["instructor"].initial = instance.instructor_id

    def clean(self):
        cleaned = super().clean()

        semester = (cleaned.get("semester") or "").strip()
        cleaned["semester"] = semester
        if (
            cleaned.get("status") != CourseRun.Status.DEMO
            and not SEMESTER_RE.match(semester)
        ):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )

        raw_weeks = (cleaned.get("excluded_weeks") or "").strip()
        if raw_weeks and raw_weeks != "[]":
            weeks = []
            for part in re.split(r"[\s,]+", raw_weeks):
                if not part:
                    continue
                try:
                    weeks.append(int(part))
                except ValueError:
                    self.add_error(
                        "excluded_weeks", "Enter week numbers separated by commas."
                    )
                    break
            else:
                cleaned["excluded_weeks"] = weeks
        else:
            cleaned["excluded_weeks"] = []

        return cleaned
