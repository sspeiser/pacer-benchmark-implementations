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


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Includes identity attributes (semester, study program, course level,
    instructor) plus existing scheduling fields.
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
            "title": forms.TextInput(attrs={"autofocus": True}),
            "semester": forms.TextInput(),
            "study_program": forms.Select(attrs={"name": "study_program"}),
            "course_level": forms.Select(attrs={"name": "course_level"}),
            "instructor": forms.Select(attrs={"name": "instructor"}),
            "status": forms.Select(attrs={"name": "status"}),
            "start_date": forms.DateInput(attrs={"type": "date", "name": "start_date"}),
            "end_date": forms.DateInput(attrs={"type": "date", "name": "end_date"}),
            "weeks": forms.NumberInput(attrs={"type": "number"}),
            "test_date_count": forms.NumberInput(attrs={"type": "number"}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course or None

        # Build instructor candidate list: staff users + course instructors
        if self.course:
            from .models import CourseUser

            candidate_ids = set()
            # Staff users
            candidate_ids.update(
                User.objects.filter(is_staff=True).values_list("id", flat=True)
            )
            # Course instructors (even without staff role)
            candidate_ids.update(
                CourseUser.objects.filter(
                    course=self.course, is_instructor=True
                ).values_list("user_id", flat=True)
            )

            if self.instance and self.instance.instructor_id:
                candidate_ids.add(self.instance.instructor_id)

            candidates = User.objects.filter(id__in=candidate_ids).order_by("username")
            self.fields["instructor"].queryset = candidates
            # empty_label allows clearing the assigned instructor
            self.fields["instructor"].empty_label = "—"

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get("status")
        semester = cleaned_data.get("semester", "").strip()

        # Semester format validation — not enforced for Demo runs
        if status and status != CourseRun.Status.DEMO:
            semester_pattern = re.compile(r"^\d{4}-(SS|WS)$")
            if semester and not semester_pattern.match(semester):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )

        return cleaned_data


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
