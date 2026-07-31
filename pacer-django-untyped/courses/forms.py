"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms

from .models import CourseRun, CourseUser

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """Form for creating and editing a course run."""

    title = forms.CharField(
        label="Title",
        max_length=255,
        widget=forms.TextInput(attrs={"maxlength": "255"}),
    )
    semester = forms.CharField(
        label="Semester",
        max_length=50,
        required=False,
        widget=forms.TextInput(attrs={"maxlength": "9", "placeholder": "2026-WS"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "—"), *CourseRun.StudyProgram.choices],
        required=False,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "—"), *CourseRun.CourseLevel.choices],
        required=False,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=None,  # Set by view
        required=False,
        empty_label="—",
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("", "—"), *CourseRun.Status.choices],
        initial=CourseRun.Status.ACTIVE,
    )
    start_date = forms.DateField(
        label="Start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", widget=forms.DateInput(attrs={"type": "date"})
    )
    weeks = forms.IntegerField(
        label="Weeks", initial=12, min_value=1, max_value=52
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Comma-separated week numbers"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count", initial=6, min_value=0, max_value=30
    )

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        if course:
            self._populate_instructor_choices()

    def _populate_instructor_choices(self):
        """Populate instructor choices with staff users + course instructors."""
        from django.contrib.auth import get_user_model

        user_model = get_user_model()
        qs = user_model.objects.filter(is_staff=True)
        # Also include course instructors (even if not staff)
        instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)
        qs = qs | user_model.objects.filter(id__in=instructor_ids)
        qs = qs.distinct().order_by("username")
        self.fields["instructor"].queryset = qs

    def clean_excluded_weeks(self):
        raw = self.cleaned_data.get("excluded_weeks", "").strip()
        if not raw:
            return []
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        try:
            return [int(p) for p in parts]
        except ValueError as err:
            raise forms.ValidationError(
                "Excluded weeks must be integers."
            ) from err

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester", "").strip()
        status = cleaned.get("status", "")

        # Demo runs are exempt from semester format validation
        if status != CourseRun.Status.DEMO.value:
            if semester and not SEMESTER_RE.match(semester):
                self.add_error(
                    "semester", "Semester must look like 2026-WS or 2026-SS."
                )

        return cleaned

    def save(self, course, courserun=None):
        """Save or update a CourseRun instance."""
        if courserun is None:
            courserun = CourseRun(course=course)

        courserun.title = self.cleaned_data["title"]
        courserun.semester = self.cleaned_data.get("semester", "").strip() or None
        courserun.study_program = (
            self.cleaned_data.get("study_program") or None
        )
        courserun.course_level = self.cleaned_data.get("course_level") or None
        courserun.instructor = self.cleaned_data.get("instructor")
        courserun.status = self.cleaned_data.get("status", CourseRun.Status.ACTIVE)
        courserun.start_date = self.cleaned_data["start_date"]
        courserun.end_date = self.cleaned_data["end_date"]
        courserun.weeks = self.cleaned_data["weeks"]
        courserun.excluded_weeks = self.cleaned_data["excluded_weeks"]
        courserun.test_date_count = self.cleaned_data["test_date_count"]
        courserun.save()
        return courserun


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
