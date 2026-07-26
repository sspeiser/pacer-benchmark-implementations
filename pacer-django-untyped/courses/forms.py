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


class CourseRunForm(forms.ModelForm):
    """
    Form for creating/editing a course run with identity attributes.

    The course is fixed by the URL context and not exposed as a form field.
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
            "title": forms.TextInput(attrs={"type": "text"}),
            "semester": forms.TextInput(attrs={"type": "text"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(),
            "excluded_weeks": forms.Textarea(attrs={"rows": 2}),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        if course:
            self._populate_instructor_choices()
        # Make semester optional
        self.fields["semester"].required = False
        self.fields["study_program"].required = False
        self.fields["course_level"].required = False
        self.fields["instructor"].required = False

    def _populate_instructor_choices(self):
        """
        Set instructor candidates: every staff user plus every course instructor.
        """
        if not self.course:
            return
        user_model = get_user_model()
        # Staff users
        staff_ids = set(
            user_model.objects.filter(is_staff=True).values_list("id", flat=True)
        )
        # Course instructors
        instructor_ids = set(
            CourseUser.objects.filter(
                course=self.course, is_instructor=True
            ).values_list("user_id", flat=True)
        )
        # If editing an existing run that has an assigned instructor not in either list,
        # include them too
        if self.instance and self.instance.pk and self.instance.instructor_id:
            instructor_ids.add(self.instance.instructor_id)

        all_candidate_ids = staff_ids | instructor_ids
        candidates = user_model.objects.filter(id__in=all_candidate_ids).order_by("username")

        self.fields["instructor"].queryset = candidates
        # Add a blank option so instructor is optional
        self.fields["instructor"].empty_label = "— Choose instructor —"

    def clean_excluded_weeks(self):
        """Handle empty excluded_weeks input."""
        value = self.cleaned_data.get("excluded_weeks", "")
        if not value:
            return []
        return value

    def clean(self):
        """Cross-field validation — semester format depends on status."""
        cleaned = super().clean()
        semester = cleaned.get("semester", "")
        status = cleaned.get("status", "active")
        # If semester is empty, that's fine (optional)
        if not semester:
            return cleaned
        # Demo runs skip the format validation
        if status == "demo":
            return cleaned
        if not SEMESTER_RE.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS.",
            )
        return cleaned

    def save(self, commit=True):
        """Save handling for nullable fields that receive empty strings."""
        obj = super().save(commit=False)
        # Convert empty strings to None for nullable CharFields
        for field_name in ("semester", "study_program", "course_level"):
            if getattr(obj, field_name, None) == "":
                setattr(obj, field_name, None)
        if commit:
            obj.save()
        return obj
