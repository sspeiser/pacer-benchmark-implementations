"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""
from __future__ import annotations

from datetime import date, time
from typing import TYPE_CHECKING

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

if TYPE_CHECKING:
    from courses.models import Course


class CreateTestDatesForm(forms.Form):
    """Form for generating test dates for a course run."""

    first_date = forms.DateField(
        label="First date", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="First time", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval — weeks between generated test dates", min_value=1, max_value=30
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates to generate", min_value=1, max_value=30
    )

    def get_skip_dates(self) -> set[date]:
        skip_dates: set[date] = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates


semester_validator = RegexValidator(
    regex=r"^\d{4}-(SS|WS)$",
    message="Semester must look like 2026-WS or 2026-SS.",
)


class CourseRunForm(forms.Form):
    """Form for creating and editing course runs."""

    title = forms.CharField(
        label="Title", max_length=255, widget=forms.TextInput
    )
    semester = forms.CharField(
        label="Semester", max_length=10, required=False, widget=forms.TextInput
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor", queryset=None, required=False, widget=forms.Select
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    start_date = forms.DateField(
        label="Start date", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    def __init__(self, *args, course=None, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Set instructor queryset dynamically
        if course is not None and self.fields.get("instructor"):
            from accounts.models import User

            qs1 = User.objects.filter(is_staff=True)
            qs2 = (
                User.objects.filter(
                    course_users__is_instructor=True, course_users__course=course
                )
                .distinct()
            )
            merged = qs1.union(qs2).distinct()
            self.fields["instructor"].queryset = merged

        if instance is not None:
            self.initial["title"] = instance.title or ""
            self.initial["semester"] = instance.semester or ""
            self.initial["study_program"] = instance.study_program or ""
            self.initial["course_level"] = instance.course_level or ""
            self.initial["instructor"] = instance.instructor_id or None
            self.initial["status"] = instance.status or "active"
            if instance.start_date:
                self.initial["start_date"] = instance.start_date
            if instance.end_date:
                self.initial["end_date"] = instance.end_date

    def clean_semester(self):
        value = self.cleaned_data.get("semester", "")
        if not value:
            # Allow empty/blank semester with any status
            return value
        if semester_validator(value) is None:
            raise ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        return value

    def clean(self):
        cleaned = super().clean()
        semester = cleaned.get("semester", "")
        status_val = cleaned.get("status", "")

        # Demo allows any semester format (including invalid ones)
        if not semester:
            return cleaned

        is_demo = False
        for v in (self.data.get("status", ""), self.initial.get("status")):
            if v == "demo":
                is_demo = True
                break

        # Non-demo with a non-blank semester — validate format
        if not is_demo and semester_validator(semester) is None:
            raise ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        return cleaned

    def save_to_instance(self, instance, course):
        """Populate an existing CourseRun instance with form data."""
        instance.title = self.cleaned_data["title"]
        instance.semester = self.cleaned_data.get("semester", "")
        instance.study_program = self.cleaned_data.get("study_program", "")
        instance.course_level = self.cleaned_data.get("course_level", "")

        inst_val = self.cleaned_data.get("instructor")
        if inst_val:
            instance.instructor_id = inst_val.pk
        else:
            instance.instructor_id = None

        status_map = {
            "active": "Active",
            "completed": "Completed",
            "demo": "Demo",
        }
        instance.status = status_map.get(
            self.cleaned_data.get("status", "active"), "Active"
        )

        sd = self.cleaned_data.get("start_date")
        if sd:
            instance.start_date = sd
        ed = self.cleaned_data.get("end_date")
        if ed:
            instance.end_date = ed

        return instance
