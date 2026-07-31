"""Forms for the courses app."""

from __future__ import annotations

import re
from datetime import date

from django import forms
from django.contrib.auth import get_user_model

from .models import CourseRun


class CourseRunForm(forms.ModelForm):
    """Form for creating and editing a course run."""

    class Meta:
        model = CourseRun
        fields = [
            "title", "semester", "study_program", "course_level", "instructor",
            "status", "start_date", "end_date", "weeks", "excluded_weeks",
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
            "weeks": forms.NumberInput(attrs={"type": "number"}),
            "excluded_weeks": forms.TextInput(),
            "test_date_count": forms.NumberInput(attrs={"type": "number"}),
        }

    def __init__(self, *args: any, **kwargs: any):
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)
        # These fields have model defaults so aren't required in the form
        self.fields["weeks"].required = False
        self.fields["test_date_count"].required = False
        if not self.instance.pk:
            self.fields["status"].initial = CourseRun.Status.ACTIVE
        if self.course:
            instructor_ids: set[int] = set()
            User = get_user_model()
            instructor_ids.update(
                User.objects.filter(is_staff=True).values_list("id", flat=True)
            )
            from .models import CourseUser
            instructor_ids.update(
                CourseUser.objects.filter(course=self.course, is_instructor=True)
                .values_list("user_id", flat=True)
            )
            if self.instance and self.instance.instructor_id:
                instructor_ids.add(self.instance.instructor_id)
            choices = [("", "—")]
            users = User.objects.filter(id__in=instructor_ids).order_by("username")
            for u in users:
                choices.append((u.id, u.username))
            self.fields["instructor"].choices = choices
        if not self.instance.pk:
            self.fields["weeks"].initial = 12
            self.fields["test_date_count"].initial = 6
            self.fields["excluded_weeks"].initial = ""
            self.fields["status"].initial = CourseRun.Status.ACTIVE
        if self.instance.pk and self.instance.excluded_weeks:
            self.initial["excluded_weeks"] = ",".join(
                str(w) for w in self.instance.excluded_weeks
            )

    def clean_excluded_weeks(self) -> list[int]:
        raw = self.cleaned_data.get("excluded_weeks", "")
        if not raw or not raw.strip():
            return []
        try:
            return [int(w.strip()) for w in raw.split(",") if w.strip()]
        except ValueError:
            raise forms.ValidationError(
                "Excluded weeks must be comma-separated integers."
            )

    def clean_weeks(self) -> int:
        val = self.cleaned_data.get("weeks")
        return val if val else 12

    def clean_test_date_count(self) -> int:
        val = self.cleaned_data.get("test_date_count")
        return val if val else 6

    def clean(self) -> dict[str, any]:
        cleaned = super().clean()
        semester = cleaned.get("semester", "") or ""
        status = cleaned.get("status", "active") or "active"
        cleaned["status"] = status  # Ensure default is saved
        if status != CourseRun.Status.DEMO and semester:
            pattern = r"^\d{4}-(SS|WS)$"
            if not re.match(pattern, semester):
                self.add_error(
                    "semester",
                    "Semester must look like 2026-WS or 2026-SS.",
                )
        return cleaned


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
        label="Optional: First skip date", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    skip_date_2 = forms.DateField(
        label="Optional: Second skip date", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    skip_date_3 = forms.DateField(
        label="Optional: Third skip date", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    remove_existing_test_dates = forms.BooleanField(
        label="Remove existing test dates without registrations", required=False
    )

    def get_skip_dates(self) -> set[date]:
        skip_dates: set[date] = set()
        for field_name in ("skip_date_1", "skip_date_2", "skip_date_3"):
            skip_date = self.cleaned_data.get(field_name)
            if skip_date:
                skip_dates.add(skip_date)
        return skip_dates
