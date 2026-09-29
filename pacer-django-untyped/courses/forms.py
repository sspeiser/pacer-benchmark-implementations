"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, CourseUser

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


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


def _instructor_choices(course, current_instructor_id=None):
    """
    Candidate instructors for a course run: every staff user together with
    every instructor of the course. The currently assigned instructor is
    always included, even if they match neither condition.
    """
    user_model = get_user_model()
    labels = {}
    for user in user_model.objects.filter(is_staff=True).order_by("username"):
        labels[user.pk] = user.username
    course_instructor_ids = list(
        CourseUser.objects.filter(course=course, is_instructor=True).values_list(
            "user_id", flat=True
        )
    )
    if course_instructor_ids:
        for user in user_model.objects.filter(pk__in=course_instructor_ids).order_by(
            "username"
        ):
            labels[user.pk] = user.username
    if current_instructor_id is not None and current_instructor_id not in labels:
        user = user_model.objects.filter(pk=current_instructor_id).first()
        if user is not None:
            labels[user.pk] = user.username
    return list(labels.items())


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run.

    The run's course is fixed by the page and is not a form field.
    The semester format (e.g. 2026-WS) is validated unless the run's status
    is Demo, in which case the format is not enforced.
    """

    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 3, 7"}),
        help_text="Comma-separated week numbers to omit from scheduling (default: none)",
    )

    class Meta:
        model = CourseRun
        fields = (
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
        )
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(attrs={"type": "number"}),
            "test_date_count": forms.NumberInput(attrs={"type": "number"}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        if course is not None:
            current_instructor_id = self.instance.instructor_id if self.instance else None
            self.fields["instructor"].choices = _instructor_choices(
                course, current_instructor_id
            )
        if self.instance and self.instance.pk:
            excluded = self.instance.excluded_weeks or []
            self.initial["excluded_weeks"] = ", ".join(str(w) for w in excluded)

    def clean_excluded_weeks(self):
        raw = (self.cleaned_data.get("excluded_weeks") or "").strip()
        if not raw or raw == "[]":
            return []
        weeks = []
        for part in re.split(r"[,\s]+", raw):
            if not part:
                continue
            try:
                weeks.append(int(part))
            except ValueError:
                raise forms.ValidationError(
                    "Excluded weeks must be a list of week numbers, e.g. 3, 7."
                ) from None
        return weeks

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status")
        semester = (cleaned_data.get("semester") or "").strip()
        if semester and status != CourseRun.Status.DEMO and not SEMESTER_RE.match(semester):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )
        return cleaned_data
