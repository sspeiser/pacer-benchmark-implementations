"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""

from __future__ import annotations

import re
from datetime import date

from django import forms
from django.contrib.auth import get_user_model

from .models import Course, CourseRun, CourseUser

User = get_user_model()


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.

    Fields:
        title: Free-text identifier for the run
        semester: Text matching YYYY-SS or YYYY-WS (except for Demo runs)
        study_program: BIF or BWI
        course_level: PRO-1 or PRO-2
        instructor: Staff user or course instructor
        status: Active, Completed, or Demo
        start_date: Date field
        end_date: Date field
        weeks: Integer (default 12)
        excluded_weeks: List of week numbers to exclude
        test_date_count: Integer (default 6)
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
            "semester": forms.TextInput(attrs={"class": "form-control", "placeholder": "2026-WS"}),
            "study_program": forms.Select(attrs={"class": "form-control"}),
            "course_level": forms.Select(attrs={"class": "form-control"}),
            "instructor": forms.Select(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
            "start_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "end_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "weeks": forms.NumberInput(attrs={"class": "form-control"}),
            "test_date_count": forms.NumberInput(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        # Course is passed in to filter instructor candidates
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        if self.course:
            self._setup_instructor_choices()

    def _setup_instructor_choices(self):
        """
        Set instructor choices to: every staff user + every course instructor +
        the currently assigned instructor (if any).
        """
        candidates = set()

        # All staff users (including superusers)
        staff_users = User.objects.filter(is_staff=True)
        for u in staff_users:
            candidates.add(u.id)

        # All course instructors
        course_instructors = CourseUser.objects.filter(
            course=self.course, is_instructor=True
        ).values_list("user_id", flat=True)
        for uid in course_instructors:
            candidates.add(uid)

        # Include currently assigned instructor if any (for edit form)
        if self.instance and self.instance.instructor_id:
            candidates.add(self.instance.instructor_id)

        candidate_users = User.objects.filter(id__in=candidates).order_by("username")

        self.fields["instructor"].queryset = candidate_users
        # Set choices for the select widget
        self.fields["instructor"].choices = [
            (u.id, u.username) for u in candidate_users
        ]

    def clean_semester(self):
        """
        Validate semester format unless status is Demo.
        Note: Cross-field validation (semester + status) happens in clean().
        """
        return self.cleaned_data.get("semester", "")

    def clean(self):
        """
        Cross-field validation: semester format depends on status.
        Demo runs are exempt from semester format validation.
        """
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "")
        status = cleaned_data.get("status", "active")

        # Demo runs are exempt from semester format validation
        if status == "demo":
            return cleaned_data

        # If empty, that's fine (it just shows Needs review)
        if not semester:
            return cleaned_data

        # Validate format: exactly 4 digits, hyphen, SS or WS
        pattern = re.compile(r"^\d{4}-(SS|WS)$")
        if not pattern.match(semester):
            self.add_error(
                "semester",
                "Semester must look like 2026-WS or 2026-SS."
            )

        return cleaned_data

    def save(self, commit: bool = True):
        """
        Override save to set the course from the constructor parameter.
        The course is determined by the page context, not user input.
        """
        obj = super().save(commit=False)
        if self.course:
            obj.course = self.course
        if commit:
            obj.save()
        return obj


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
