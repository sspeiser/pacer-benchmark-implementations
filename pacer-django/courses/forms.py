"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

from datetime import date
import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, TestDate

User = get_user_model()

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class SemesterField(forms.CharField):
    """
    Text field for semester with format validation.

    Validates that the semester matches the pattern YYYY-SS or YYYY-WS.
    Validation can be bypassed by setting bypass_validation=True,
    which is used for Demo runs.
    """

    default_error_messages = {
        "invalid_semester": "Semester must look like 2026-WS or 2026-SS.",
    }

    def __init__(self, *args: any, **kwargs: any) -> None:
        # Store whether validation should be bypassed (for Demo runs)
        self.bypass_validation = kwargs.pop("bypass_validation", False)
        super().__init__(*args, **kwargs)

    def validate(self, value: str | None) -> None:
        super().validate(value)
        if self.bypass_validation:
            return  # Demo runs don't need semester validation
        if value and not SEMESTER_PATTERN.match(value):
            raise forms.ValidationError(
                self.error_messages["invalid_semester"],
                code="invalid_semester",
            )


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Used for both create and edit pages. Handles identity fields,
    scheduling parameters, and semester format validation.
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
            "title": forms.TextInput(attrs={"class": "form-input"}),
            "semester": forms.TextInput(attrs={"class": "form-input"}),
            "study_program": forms.Select(attrs={"class": "form-select"}),
            "course_level": forms.Select(attrs={"class": "form-select"}),
            "instructor": forms.Select(attrs={"class": "form-select"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "start_date": forms.DateInput(attrs={"type": "date", "class": "form-input"}),
            "end_date": forms.DateInput(attrs={"type": "date", "class": "form-input"}),
            "weeks": forms.NumberInput(attrs={"type": "number", "class": "form-input"}),
            "excluded_weeks": forms.TextInput(attrs={"class": "form-input"}),
            "test_date_count": forms.NumberInput(attrs={"type": "number", "class": "form-input"}),
        }

    def __init__(self, *args: any, **kwargs: any) -> None:
        # Extract course from kwargs to limit instructor options
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        # Set up instructor choices
        self._setup_instructor_choices()

    def _setup_instructor_choices(self) -> None:
        """
        Configure the instructor field to show all staff users plus
        course instructors.
        """
        if self.course is None:
            return

        # Gather candidate IDs: staff users + course instructors
        candidate_ids = set()

        # All staff users (is_staff=True)
        staff_ids = User.objects.filter(is_staff=True).values_list("id", flat=True)
        candidate_ids.update(staff_ids)

        # All instructors of this course
        from .models import CourseUser
        instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)
        candidate_ids.update(instructor_ids)

        # Get the users and their usernames as display text
        candidates = User.objects.filter(id__in=candidate_ids).order_by("username")
        choices = [(u.id, u.username) for u in candidates]

        # Ensure current instructor (if any) is in options
        if self.instance and self.instance.pk and self.instance.instructor_id:
            current_instructor_id = self.instance.instructor_id
            if not any(c[0] == current_instructor_id for c in choices):
                current_user = User.objects.get(id=current_instructor_id)
                choices.append((current_instructor_id, current_user.username))

        # Sort by username
        choices.sort(key=lambda c: c[1])

        self.fields["instructor"].choices = [("", "---------")] + choices

    def clean(self) -> dict:
        cleaned_data = super().clean()
        return cleaned_data

    @property
    def is_demo(self) -> bool:
        """
        Whether the run's status is Demo.

        For model instances, use instance value; for forms, use form data.
        """
        # Check form data first (for new runs)
        status = self.cleaned_data.get("status") if self.is_bound else None
        if not status and self.instance:
            status = self.instance.status
        return status == CourseRun.Status.DEMO


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        first_date: Date of the first test
        first_time: Time of day for all tests
        interval: Weeks between tests (1-30)
        number_of_tests: Total tests to generate (1-30)
        skip_date_1/2/3: Optional dates to skip
        remove_existing_test_dates: Clear existing unregistered dates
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

    def get_skip_dates(self) -> set[date]:
        """
        Get all specified skip dates as a set.

        Returns:
            Set of dates to skip during test date generation
        """
        skip_dates: set[date] = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates
