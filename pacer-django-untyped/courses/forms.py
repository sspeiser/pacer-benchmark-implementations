"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

import re

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun, CourseUser

User = get_user_model()


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Includes identity attributes (semester, study_program, course_level,
    instructor) and basic scheduling parameters.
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
            "test_date_count",
        ]
        widgets = {
            "title": forms.TextInput(),
            "semester": forms.TextInput(attrs={"placeholder": "e.g. 2026-WS"}),
            "study_program": forms.Select(),
            "course_level": forms.Select(),
            "instructor": forms.Select(),
            "status": forms.Select(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "weeks": forms.NumberInput(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course
        self._populate_instructor_choices()

        # Set defaults for new runs
        if not self.instance.pk:
            self.fields["weeks"].initial = 12
            self.fields["test_date_count"].initial = 6
            self.fields["status"].initial = "active"

    def _populate_instructor_choices(self):
        """
        Populate instructor field with union of staff users and course instructors.

        Per spec: every staff user + every instructor of the course.
        The currently assigned instructor (if any) is always included.
        """
        if not self.course:
            return

        # Get all staff users
        staff_users = User.objects.filter(is_staff=True)

        # Get all course instructors (from CourseUser.is_instructor)
        course_instructor_ids = (
            CourseUser.objects.filter(course=self.course, is_instructor=True)
            .values_list("user_id", flat=True)
        )

        # Union of staff + course instructors
        candidate_ids = set(staff_users.values_list("id", flat=True)) | set(course_instructor_ids)

        # If the current run has an instructor, always include them
        if self.instance.pk and self.instance.instructor_id:
            candidate_ids.add(self.instance.instructor_id)

        candidates = User.objects.filter(id__in=candidate_ids).order_by("username")

        self.fields["instructor"].queryset = candidates
        # Include option to choose no instructor
        self.fields["instructor"].empty_label = "— Unassigned —"

    def clean(self):
        """
        Cross-field validation: validate semester format.

        Format rule: must match YYYY-SS or YYYY-WS (e.g., 2026-SS).
        Exception: Demo runs may have any semester value (or none).
        """
        cleaned = super().clean()
        semester = cleaned.get("semester", "") or ""
        status = cleaned.get("status", "active")

        # Empty semester is always allowed (will show as Needs review)
        if not semester.strip():
            return cleaned

        # Demo runs are exempt from format rule
        if status == "demo":
            return cleaned

        # Validate format for non-Demo runs
        pattern = r"^\d{4}-(SS|WS)$"
        if not re.match(pattern, semester.strip()):
            self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

        # Normalize whitespace before saving
        cleaned["semester"] = semester.strip()
        return cleaned

    def save(self, commit=True):
        """
        Override save to set course on the instance.
        """
        if not self.instance.pk:
            # New run - set the course
            self.instance.course = self.course
        return super().save(commit=commit)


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
