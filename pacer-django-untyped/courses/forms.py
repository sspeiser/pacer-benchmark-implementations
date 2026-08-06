"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re
from datetime import date, time as dt_time, timedelta

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from .models import CourseRun

User = get_user_model()

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.
    
    Collects identity attributes (semester, study program, course level,
    instructor) plus scheduling parameters.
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
            "title": forms.TextInput(attrs={"placeholder": "e.g. 2026-WS_BIF_PRO-1"}),
            "semester": forms.TextInput(attrs={"placeholder": "e.g. 2026-WS"}),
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
        if course:
            self._setup_instructor_choices(course)

    def _setup_instructor_choices(self, course):
        """
        Set instructor choices to staff users + course instructors.
        
        This ensures that:
        1. Staff users who are not course instructors can be assigned
        2. Course instructors who are not staff can also be assigned
        """
        from .models import CourseUser
        
        # Get all staff users (is_staff=True)
        staff_users = User.objects.filter(is_staff=True)
        
        # Get all course instructors
        course_instructor_ids = CourseUser.objects.filter(
            course=course,
            is_instructor=True
        ).values_list("user_id", flat=True)
        
        # Union of staff users and course instructors
        instructor_ids = set(staff_users.values_list("id", flat=True)) | set(course_instructor_ids)
        
        all_instructors = User.objects.filter(id__in=instructor_ids).order_by("username")
        
        self.fields["instructor"].queryset = all_instructors
        # Set choices for both create and edit
        self.fields["instructor"].choices = [
            ("", "------")
        ] + [(u.id, u.username) for u in all_instructors]
        
        # If editing an existing run with assigned instructor not in list,
        # keep the current instructor in the choices
        if self.instance and self.instance.pk:
            current_instructor = getattr(self.instance, "instructor", None)
            if current_instructor and current_instructor.id not in instructor_ids:
                new_choices = self.fields["instructor"].choices
                # Prepend current instructor
                user_options = [(u.id, u.username) for u in User.objects.filter(id=current_instructor.id)]
                if user_options:
                    self.fields["instructor"].choices = [
                        ("", "------")
                    ] + user_options + [c for c in new_choices[1:]]

    def clean_semester(self):
        """
        Validate semester format unless status is Demo.
        
        Demo runs are exempt from the semester format rule.
        """
        semester = self.cleaned_data.get("semester", "")
        status = self.cleaned_data.get("status", "active")
        
        # If semester is empty, that's fine (unset)
        if not semester:
            return semester
        
        # Demo runs skip validation
        if status == "demo":
            return semester
        
        # Validate format: YYYY-SS or YYYY-WS
        if not SEMESTER_PATTERN.match(semester):
            raise ValidationError(
                "Semester must look like 2026-WS or 2026-SS."
            )
        
        return semester

    def clean(self):
        """
        Cross-field validation: semester format depends on status.
        
        Re-run semester validation considering the final status value.
        """
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester", "")
        status = cleaned_data.get("status", "active")
        
        if semester and status != "demo" and not SEMESTER_PATTERN.match(semester):
            raise ValidationError(
                {"semester": "Semester must look like 2026-WS or 2026-SS."}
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
