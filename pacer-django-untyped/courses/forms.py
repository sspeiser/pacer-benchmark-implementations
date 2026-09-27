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

    Fields match the specification: title, semester, study_program,
    course_level, instructor, status, start_date, end_date, weeks,
    excluded_weeks, test_date_count.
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
            "excluded_weeks": forms.HiddenInput(),
            "test_date_count": forms.NumberInput(),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        # Populate instructor choices: staff users + course instructors
        if course:
            self.fields["instructor"].queryset = self._get_instructor_candidates(course)

        # Set defaults for new instances
        if not self.instance.pk:
            self.fields["status"].initial = CourseRun.Status.ACTIVE
            self.fields["weeks"].initial = 12
            self.fields["test_date_count"].initial = 6
            self.fields["excluded_weeks"].initial = []

    def _get_instructor_candidates(self, course):
        """
        Get all staff users plus course instructors as candidate instructors.
        
        Per Requirement 6: every staff user of the application together with
        every instructor of the course. If current run has an assigned
        instructor, they should always be among the options.
        """
        candidates = set()

        # All staff users
        candidates.update(User.objects.filter(is_staff=True).values_list("id", flat=True))

        # All course instructors
        candidates.update(
            course.course_users.filter(is_instructor=True)
            .values_list("user_id", flat=True)
        )

        return User.objects.filter(id__in=candidates).distinct().order_by("username")

    def clean(self):
        """
        Cross-field validation: semester format is enforced for non-Demo runs.
        
        Per Requirement 7: Demo runs are exempt from the semester format rule.
        For all other statuses, enforce ^\\d{4}-(SS|WS)$ format.
        
        This uses clean() rather than clean_semester() because status appears
        after semester in Meta.fields, so we need cross-field validation.
        """
        cleaned_data = super().clean()
        
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status", CourseRun.Status.ACTIVE)

        # If there are already errors (from individual field validation), 
        # don't bother with cross-field validation
        if self.errors:
            return cleaned_data

        # Empty semester is always fine (will show as Needs review)
        if not semester:
            return cleaned_data

        # Demo runs are exempt from format validation
        if status == CourseRun.Status.DEMO:
            return cleaned_data

        # For non-Demo runs, enforce the YYYY-(SS|WS) format
        pattern = r"^\d{4}-(SS|WS)$"
        if not re.match(pattern, semester):
            self.add_error(
                "semester", 
                forms.ValidationError("Semester must look like 2026-WS or 2026-SS.")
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
