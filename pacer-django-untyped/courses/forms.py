"""Forms for the courses app."""

import re

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from .models import CourseRun, Course

User = get_user_model()

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CreateTestDatesForm(forms.Form):
    """Form for generating test dates for a course run."""

    first_date = forms.DateField(
        label="Date of first test", widget=forms.DateInput(attrs={"type": "date"})
    )
    first_time = forms.TimeField(
        label="Time of test", widget=forms.TimeInput(attrs={"type": "time"})
    )
    interval = forms.IntegerField(
        label="Interval in weeks between tests", min_value=1, max_value=30,
        widget=forms.NumberInput(attrs={"type": "number"}),
    )
    number_of_tests = forms.IntegerField(
        label="Number of test dates", min_value=1, max_value=30,
        widget=forms.NumberInput(attrs={"type": "number"}),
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
        """Get all specified skip dates as a set."""
        skip_dates = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates


class CourseRunForm(forms.ModelForm):
    """Form for creating/editing a course run."""

    title = forms.CharField(
        label="Title",
        required=True,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    semester = forms.CharField(
        label="Semester",
        required=False,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("", "---"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        widget=forms.Select,
    )
    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("", "---"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        widget=forms.Select,
    )
    instructor = forms.ModelChoiceField(
        label="Instructor",
        required=False,
        queryset=User.objects.none(),
        widget=forms.Select,
    )
    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        widget=forms.Select,
    )
    start_date = forms.DateField(
        label="Start date",
        required=True,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="End date",
        required=True,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    weeks = forms.IntegerField(
        label="Weeks",
        required=True,
        min_value=1,
        max_value=100,
        initial=12,
        widget=forms.NumberInput(attrs={"type": "number"}),
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(attrs={"type": "text"}),
    )
    test_date_count = forms.IntegerField(
        label="Test date count",
        required=True,
        min_value=0,
        initial=6,
        widget=forms.NumberInput(attrs={"type": "number"}),
    )

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial["status"] = "active"
        if course is not None:
            self._set_instructor_queryset(course)

    def _set_instructor_queryset(self, course):
        staff_ids = list(
            User.objects.filter(is_staff=True).values_list("id", flat=True)
        )
        cr_ids = list(
            User.objects.filter(
                course_users__course=course, course_users__is_instructor=True
            ).values_list("id", flat=True)
        )
        all_ids = set(staff_ids) | set(cr_ids)
        if all_ids:
            self.fields["instructor"].queryset = User.objects.filter(
                id__in=all_ids
            ).order_by("username")

    def clean_semester(self):
        """Validate semester format — exempt when status is Demo."""
        value = self.cleaned_data.get("semester", "")
        if isinstance(value, str):
            value = value.strip()
        else:
            value = ""
        # Read raw status from form data since cross-field validation
        # runs before all fields are in cleaned_data.
        status_val = self.data.get("status", "active")
        if not value:
            return ""
        if status_val == "demo":
            return value  # no format check for demo runs
        if not SEMESTER_PATTERN.match(value):
            raise ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        return value

    def clean_excluded_weeks(self):
        val = self.cleaned_data.get("excluded_weeks", "")
        if not val:
            return []
        try:
            weeks = [int(w.strip()) for w in val.split(",") if w.strip()]
            return weeks
        except ValueError:
            raise ValidationError("Excluded weeks must be comma-separated integers.")

    def save(self, commit=True):
        obj = super().save(commit=False)
        # Save start_date and end_date that we overrode in Meta/fields
        ex = self.cleaned_data.get("excluded_weeks", [])
        if isinstance(ex, str) or not hasattr(ex, "__iter__"):
            ex = []
        obj.excluded_weeks = ex
        obj.weeks = self.cleaned_data["weeks"]
        obj.test_date_count = self.cleaned_data["test_date_count"]
        if commit:
            obj.save()
            self.save_m2m()
        return obj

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
