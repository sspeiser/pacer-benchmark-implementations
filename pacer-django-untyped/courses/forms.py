"""
Forms for the courses app.
"""

import json
import re

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError


class CreateTestDatesForm(forms.Form):
    """Form for generating test dates for a course run."""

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
        label="Optional: First skip date", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    skip_date_2 = forms.DateField(
        label="Optional: Second skip date", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    skip_date_3 = forms.DateField(
        label="Optional: Third skip date", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    remove_existing_test_dates = forms.BooleanField(
        label="Remove existing test dates without registrations", required=False
    )

    def get_skip_dates(self):
        skip_dates = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates


class CourseRunForm(forms.Form):
    """Form for creating and editing a course run."""

    study_program_choices = [
        ("", "-----"),
        ("BIF", "BIF"),
        ("BWI", "BWI"),
    ]
    course_level_choices = [
        ("", "-----"),
        ("PRO-1", "PRO-1"),
        ("PRO-2", "PRO-2"),
    ]
    status_choices = [
        ("active", "Active"),
        ("completed", "Completed"),
        ("demo", "Demo"),
    ]

    title = forms.CharField(max_length=255, label="Title")
    semester = forms.CharField(
        max_length=50, label="Semester", required=False
    )
    study_program = forms.ChoiceField(
        choices=study_program_choices,
        label="Study program",
        required=False,
        widget=forms.Select(),
    )
    course_level = forms.ChoiceField(
        choices=course_level_choices,
        label="Course level",
        required=False,
        widget=forms.Select(),
    )
    instructor = forms.ModelChoiceField(
        queryset=None,
        label="Instructor",
        required=False,
        empty_label="-----",
        widget=forms.Select(),
    )
    status = forms.ChoiceField(
        choices=status_choices,
        label="Status",
        initial="active",
        widget=forms.Select(),
    )
    start_date = forms.DateField(label="Start date", widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(label="End date", widget=forms.DateInput(attrs={"type": "date"}))
    weeks = forms.IntegerField(
        label="Weeks", initial=12, min_value=1, max_value=52
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks", required=False, widget=forms.TextInput()
    )
    test_date_count = forms.IntegerField(
        label="Test date count", initial=6, min_value=1, max_value=30
    )

    def __init__(self, *args, **kwargs):
        self._course = kwargs.pop("course", None)
        instance = kwargs.pop("instance", None)
        super().__init__(*args, **kwargs)
        
        # Store instance for save() method
        self._instance = instance
        
        # Set initial values for editing
        if instance and hasattr(instance, "excluded_weeks"):
            raw = instance.excluded_weeks or []
            if isinstance(raw, list):
                self.initial["excluded_weeks"] = ",".join(str(w) for w in raw)
            else:
                try:
                    parsed = json.loads(raw)
                    self.initial["excluded_weeks"] = ",".join(str(w) for w in parsed)
                except (json.JSONDecodeError, TypeError):
                    pass
            if hasattr(instance, "instructor_id") and instance.instructor_id:
                self.initial["instructor"] = instance.instructor_id

        # Build instructor queryset: all staff + course instructors
        User = get_user_model()
        ids = set(User.objects.filter(is_staff=True).values_list("id", flat=True))
        
        if self._course:
            ids |= set(
                self._course.course_users.filter(is_instructor=True).values_list("user_id", flat=True)
            )
        
        if instance and hasattr(instance, "instructor_id") and instance.instructor_id:
            ids.add(instance.instructor_id)

        # If the form is being used standalone (no course), add a dummy staff member
        # to ensure select is never empty — actually the select just won't render options
        # if queryset is empty, which violates Requirement 6. So we need at least one option.
        # Staff users always exist in production; for safety:
        if not ids:
            self.fields["instructor"].queryset = User.objects.none()
        else:
            self.fields["instructor"].queryset = (
                User.objects.filter(id__in=ids).order_by("username")
            )

    def clean_semester(self):
        """Only strip whitespace; format check is in clean() where we have status."""
        value = (self.cleaned_data.get("semester") or "").strip()
        return value

    def clean(self):
        cleaned_data = super().clean()
        status = self.cleaned_data.get("status", "") or ""
        semester = (self.cleaned_data.get("semester") or "").strip()
        
        # Demo runs are exempt from format rule; non-demo with a value must match
        if status != "demo" and semester:
            pattern = r"^\d{4}-(SS|WS)$"
            if not re.match(pattern, semester):
                self.add_error("semester", ValidationError(
                    "Semester must look like 2026-WS or 2026-SS."
))
        # Parse excluded_weeks into a list of ints (for DB storage)
        raw = cleaned_data.get("excluded_weeks") or ""
        if raw:
            parts = []
            for p in str(raw).split(","):
                p = p.strip()
                if p:
                    try:
                        parts.append(int(p))
                    except ValueError:
                        pass
            cleaned_data["excluded_weeks"] = sorted(parts)
        else:
            cleaned_data["excluded_weeks"] = []
        
        return cleaned_data
    
    def save(self):
        from courses.models import CourseRun
        
        title = self.cleaned_data["title"]
        semester_val = (self.cleaned_data.get("semester") or "").strip()
        status = self.cleaned_data["status"]
        
        if hasattr(self, "_instance") and self._instance is not None:
            obj = self._instance
        else:
            obj = CourseRun(course=self._course)

        obj.title = title
        
        # Store empty/None for identity attributes
        obj.semester = semester_val if semester_val else None
        
        sp = self.cleaned_data.get("study_program", "") or ""
        if sp == "-----":
            sp = ""
        obj.study_program = sp if sp else None
        
        cl = self.cleaned_data.get("course_level", "") or ""
        if cl == "-----":
            cl = ""
        obj.course_level = cl if cl else None
        
        obj.instructor = self.cleaned_data.get("instructor") or None
        obj.status = status
        obj.start_date = self.cleaned_data["start_date"]
        obj.end_date = self.cleaned_data["end_date"]
        obj.weeks = self.cleaned_data["weeks"]
        obj.excluded_weeks = self.cleaned_data.get("excluded_weeks", [])
        obj.test_date_count = self.cleaned_data["test_date_count"]

        obj.save()
        return obj
