"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""


import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun

User = get_user_model()


SEMESTER_REGEX = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing a course run.
    
    Exposes identity attributes (semester, study program, course level,
    instructor) plus the existing scheduling fields.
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
            "title": forms.TextInput(attrs={"class": "input-text"}),
            "semester": forms.TextInput(attrs={"class": "input-text"}),
            "study_program": forms.Select(attrs={"class": "select"}),
            "course_level": forms.Select(attrs={"class": "select"}),
            "instructor": forms.Select(attrs={"class": "select"}),
            "status": forms.Select(attrs={"class": "select"}),
            "start_date": forms.DateInput(attrs={"type": "date", "class": "input-date"}),
            "end_date": forms.DateInput(attrs={"type": "date", "class": "input-date"}),
            "weeks": forms.NumberInput(attrs={"type": "number", "class": "input-number"}),
            "excluded_weeks": forms.TextInput(),
            "test_date_count": forms.NumberInput(attrs={"type": "number", "class": "input-number"}),
        }

    def __init__(self, *args, **kwargs):
        course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        self.course = course
        self._setup_instructor_choices()

    def _setup_instructor_choices(self):
        """
        Instructor candidates: every staff user + every course instructor.
        The run's currently assigned instructor (if any) is always included.
        """
        # Start with staff users
        candidates = User.objects.filter(is_staff=True).distinct()

        # Add course instructors
        if self.course:
            course_instructor_ids = (
                self.course.course_users
                .filter(is_instructor=True)
                .values_list("user_id", flat=True)
            )
            candidates = candidates.union(
                User.objects.filter(id__in=course_instructor_ids).distinct()
            )

        current_instructor = getattr(self.instance, "instructor_id", None)
        if current_instructor:
            candidates = candidates | User.objects.filter(id=current_instructor)

        sorted_candidates = (
            candidates.order_by("username")
            .distinct()
            .values_list("id", "username")
        )
        self.fields["instructor"].queryset = (
            User.objects.filter(id__in=[c[0] for c in sorted_candidates])
            .order_by("username")
        )

    def clean_semester(self):
        """Validate semester format (format enforced in form-level clean with status)."""
        return self.cleaned_data.get("semester", "")

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", "active")

        # Demo runs are exempt from the semester format rule (Requirement 7)
        if status != "demo":
            if semester and not SEMESTER_REGEX.match(semester):
                raise forms.ValidationError(
                    {
                        "semester": "Semester must look like 2026-WS or 2026-SS.",
                    }
                )
        return cleaned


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
