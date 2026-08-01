"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from django import forms
from django.contrib.auth import get_user_model

from .models import Course, CourseRun


class GenerateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run.

    This form collects scheduling parameters and allows instructors
    to bulk-create test dates with regular intervals.

    Attributes:
        first_date: Date of the first test
        first_time: Time of day for all tests
        interval: Weeks between tests (1-30)
        number_of_tests: Total tests to generate (1-30)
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


class CreateTestDatesForm(forms.Form):
    """
    Form for generating test dates for a course run (legacy, with skip dates).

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


class CourseRunForm(forms.ModelForm):  # type: ignore[type-arg]
    """Form for creating and editing course runs."""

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
        ]
        widgets = {
            "title": forms.TextInput(),
            "semester": forms.TextInput(),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(),
            "excluded_weeks": forms.TextInput(),
        }

    course: Course | None

    def __init__(
        self,
        *args: Any,
        course: Course | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.course = course

        user_model = get_user_model()

        # Build instructor candidates: staff users + course instructors
        # Collect Pks from both sources to avoid unique/non-unique query issues
        staff_pks = user_model.objects.filter(is_staff=True).values_list("pk", flat=True)
        if course:
            instructor_pks = user_model.objects.filter(
                course_users__course=course, course_users__is_instructor=True
            ).values_list("pk", flat=True)
            pqs = staff_pks | instructor_pks
        else:
            pqs = staff_pks

        queryset: Any = user_model.objects.filter(pk__in=pqs.distinct()).order_by("username")

        # If editing, ensure current instructor is in the options
        if (
            self.instance
            and self.instance.pk
            and self.instance.instructor_id
            and not queryset.filter(pk=self.instance.instructor_id).exists()
        ):
            queryset = queryset | user_model.objects.filter(pk=self.instance.instructor_id)

        instructor_field = self.fields["instructor"]
        if hasattr(instructor_field, "queryset"):
            instructor_field.queryset = queryset.order_by("username")
        if hasattr(instructor_field, "empty_label"):
            instructor_field.empty_label = "—"

        # Set defaults for new instances
        if not self.instance.pk:
            self.fields["status"].initial = "active"
            self.fields["weeks"].initial = 12
            self.fields["excluded_weeks"].initial = ""

        # Format excluded_weeks for display (JSON list -> comma-separated string)
        if self.instance.pk and self.instance.excluded_weeks:
            self.fields["excluded_weeks"].initial = ",".join(
                str(w) for w in self.instance.excluded_weeks
            )

    def clean_excluded_weeks(self) -> list[int]:
        """Parse comma-separated week numbers into a list."""
        value = self.cleaned_data.get("excluded_weeks", "")
        if not value or not value.strip():
            return []
        try:
            return [int(w.strip()) for w in value.split(",") if w.strip()]
        except ValueError as exc:
            raise forms.ValidationError(
                "Excluded weeks must be comma-separated numbers."
            ) from exc

    def clean(self) -> dict[str, Any]:
        """Cross-field validation: semester format depends on status."""
        cleaned = super().clean()
        if cleaned is None:
            cleaned = {}
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", "active")

        if semester and status != "demo" and not re.match(r"^\d{4}-(SS|WS)$", semester):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

        return cleaned
