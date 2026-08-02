"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model

User = get_user_model()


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


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.Form):
    """
    Form for creating or editing a course run.

    Validates semester format (unless status is Demo).
    """

    title = forms.CharField(
        label="Title", max_length=255, widget=forms.TextInput()
    )
    semester = forms.CharField(
        label="Semester", max_length=20, required=False, widget=forms.TextInput()
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "---------"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select(),
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "---------"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select(),
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        queryset=User.objects.none(),
        required=False,
        empty_label="---------",
        widget=forms.Select(),
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select(),
    )
    start_date = forms.DateField(
        label="Start date", widget=forms.DateInput(attrs={"type": "date"})
    )
    end_date = forms.DateField(
        label="End date", widget=forms.DateInput(attrs={"type": "date"})
    )
    weeks = forms.IntegerField(
        label="Weeks", initial=12, min_value=1
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(),
        help_text="Comma-separated week numbers to exclude (e.g., 5,7)",
    )
    test_date_count = forms.IntegerField(
        label="Test date count", initial=6, min_value=0
    )

    def __init__(self, *args, course=None, **kwargs):
        instance = kwargs.pop("instance", None)
        super().__init__(*args, **kwargs)
        self.course = course

        if course:
            # Instructor candidates: staff users + course instructors
            instructor_pks = set(
                course.course_users.filter(is_instructor=True).values_list(
                    "user_id", flat=True
                )
            )
            staff_pks = set(User.objects.filter(is_staff=True).values_list("id", flat=True))
            all_pks = instructor_pks | staff_pks
            self.fields["instructor"].queryset = User.objects.filter(
                pk__in=all_pks
            ).order_by("username")

        # Pre-populate fields from instance for edit
        if instance is not None:
            if instance.instructor_id:
                qs = self.fields["instructor"].queryset
                if not qs.filter(pk=instance.instructor_id).exists():
                    self.fields["instructor"].queryset = (
                        qs | User.objects.filter(pk=instance.instructor_id)
                    ).order_by("username")

            # Set initial values from instance
            self.initial["title"] = getattr(instance, "title", "")
            self.initial["semester"] = getattr(instance, "semester", "")
            self.initial["study_program"] = getattr(instance, "study_program", "")
            self.initial["course_level"] = getattr(instance, "course_level", "")
            self.initial["instructor"] = (
                instance.instructor_id if instance.instructor_id else None
            )
            self.initial["status"] = getattr(instance, "status", "active")
            self.initial["start_date"] = getattr(instance, "start_date", None)
            self.initial["end_date"] = getattr(instance, "end_date", None)
            self.initial["weeks"] = getattr(instance, "weeks", 12)
            self.initial["test_date_count"] = getattr(instance, "test_date_count", 6)
            excluded = getattr(instance, "excluded_weeks", None) or []
            if excluded:
                self.initial["excluded_weeks"] = ",".join(str(w) for w in sorted(excluded))

    def clean_semester(self):
        semester = self.cleaned_data.get("semester", "")
        status = self.cleaned_data.get("status", "active")

        # Demo runs are exempt from the semester format rule
        if status == "demo":
            return semester

        # Empty semester is allowed (shows as Needs review)
        if not semester:
            return semester

        if not SEMESTER_PATTERN.match(semester):
            raise forms.ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )

        return semester

    def clean_excluded_weeks(self):
        value = self.cleaned_data.get("excluded_weeks", "")
        if not value.strip():
            return []
        try:
            weeks = [int(w.strip()) for w in value.split(",") if w.strip()]
            return weeks
        except ValueError as exc:
            raise forms.ValidationError(
                "Excluded weeks must be comma-separated integers."
            ) from exc

    def clean(self):
        cleaned = super().clean()
        start_date = cleaned.get("start_date")
        end_date = cleaned.get("end_date")
        if start_date and end_date and end_date <= start_date:
            raise forms.ValidationError("End date must be after start date.")
        return cleaned
