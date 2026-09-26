"""Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import CourseRun, CourseUser


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields include identity attributes (semester, study program, course level,
    instructor) and status in addition to the existing scheduling fields.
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
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "semester": forms.TextInput(attrs={"class": "form-control"}),
            "study_program": forms.Select(attrs={"class": "form-control"}),
            "course_level": forms.Select(attrs={"class": "form-control"}),
            "instructor": forms.Select(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "start_date": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
            "end_date": forms.DateInput(
                attrs={"type": "date", "class": "form-control"}
            ),
            "weeks": forms.NumberInput(attrs={"class": "form-control"}),
            "excluded_weeks": forms.TextInput(attrs={"class": "form-control"}),
            "test_date_count": forms.NumberInput(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        # Set up instructor choices: staff users + course instructors
        if course:
            self.fields["instructor"].queryset = self._get_instructor_candidates()

        # Make weeks and test_date_count not required (they have model defaults)
        self.fields["weeks"].required = False
        self.fields["test_date_count"].required = False

        # Default values for new instances
        if not self.instance.pk:
            self.fields["weeks"].initial = 12
            self.fields["excluded_weeks"].initial = ""
            self.fields["test_date_count"].initial = 6
            self.fields["status"].initial = CourseRun.Status.ACTIVE
            # Set course if provided (for new runs)
            if course:
                self.instance.course = course

    def _get_instructor_candidates(self):
        """
        Get candidate users who can be assigned as instructor.

        Includes:
        - All staff users (is_staff=True)
        - All course instructors (CourseUser with is_instructor=True for this course)
        - The current run's assigned instructor (if any), to ensure it's always an option
        """
        from django.contrib.auth import get_user_model

        User = get_user_model()

        candidates = set()

        # All staff users
        candidates.update(User.objects.filter(is_staff=True).values_list("id", flat=True))

        # All instructors of the course (regardless of staff status)
        instructor_ids = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)
        candidates.update(instructor_ids)

        # The current run's assigned instructor (if any)
        if self.instance.pk and self.instance.instructor_id:
            candidates.add(self.instance.instructor_id)

        return User.objects.filter(id__in=candidates).order_by("username")

    def clean_semester(self):
        """
        Validate semester at the form level via clean() to ensure
        status is available for Demo-run exemption checking.
        
        This method is kept for API consistency but actual validation
        happens in clean().
        """
        semester = self.cleaned_data.get("semester", "").strip()
        if not semester:
            return None
        return semester
    
    def clean(self):
        """
        Cross-field validation: semester format is enforced for non-Demo runs.
        Demo runs may have any semester value (or none).
        """
        cleaned_data = super().clean()
        
        semester = cleaned_data.get("semester", "").strip()
        status = cleaned_data.get("status", CourseRun.Status.ACTIVE)
        
        # Empty semester is always allowed
        if not semester:
            return cleaned_data
        
        # Demo runs are exempt from format validation
        if status == CourseRun.Status.DEMO:
            return cleaned_data
        
        # Validate format: YYYY-SS or YYYY-WS
        pattern = r"^\d{4}-(SS|WS)$"
        if not re.match(pattern, semester):
            raise forms.ValidationError({
                "semester": "Semester must look like 2026-WS or 2026-SS."
            })
        
        return cleaned_data

    def clean_excluded_weeks(self):
        """Parse excluded_weeks as a list from string input."""
        value = self.cleaned_data.get("excluded_weeks", "")
        if not value:
            return []

        try:
            # Try to parse as JSON list
            import json

            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
            return []
        except (json.JSONDecodeError, TypeError):
            # Fallback: try comma-separated numbers
            try:
                return [
                    int(w.strip())
                    for w in value.split(",")
                    if w.strip().isdigit()
                ]
            except ValueError:
                return []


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
