"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



from django import forms
from django.db import models
from .models import CourseRun


class CourseRunForm(forms.ModelForm):
    """
    Form for creating and editing course runs.
    """
    semester = forms.CharField(
        label="Semester",
        max_length=10,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g., 2026-WS"}),
    )
    study_program = forms.ChoiceField(
        choices=[("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
    )
    course_level = forms.ChoiceField(
        choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
    )
    status = forms.ChoiceField(
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    excluded_weeks = forms.CharField(
        label="Excluded weeks",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g., 3, 5, 10"}),
        help_text="Comma-separated list of week numbers",
    )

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
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        # Extract course before calling super() to ensure it's available for queryset customization
        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        if not self.instance.pk:
            self.fields["status"].initial = "active"
            self.fields["weeks"].initial = 12
            self.fields["test_date_count"].initial = 6

        # Custom queryset for instructor field
        course = self.course or (self.instance.course if self.instance.pk else None)
        if course:
            from .models import CourseUser
            from django.contrib.auth import get_user_model
            User = get_user_model()
            # Staff users + instructors of the course
            staff_users = User.objects.filter(is_staff=True)
            course_instructors = CourseUser.objects.filter(
                course=course, is_instructor=True
            ).select_related("user").values_list("user", flat=True)

            qs = User.objects.filter(
                models.Q(is_staff=True) | models.Q(pk__in=course_instructors)
            ).order_by("username")
            self.fields["instructor"].queryset = qs

    def clean_excluded_weeks(self):
        data = self.cleaned_data.get("excluded_weeks")
        if not data:
            return []
        try:
            # If it's already a list (e.g. from an existing instance), return it as string for the form field
            # but this is a ModelForm, so we handle the input.
            if isinstance(data, list):
                return data
            return [int(w.strip()) for w in data.split(",") if w.strip()]
        except ValueError:
            raise forms.ValidationError("Excluded weeks must be a comma-separated list of integers.")

    def clean_semester(self):
        semester = self.cleaned_data.get("semester")
        status = self.cleaned_data.get("status")

        if status != "demo" and semester:
            import re
            if not re.match(r"^\d{4}-(SS|WS)$", semester):
                raise forms.ValidationError("Semester must look like 2026-WS or 2026-SS.")
        return semester

    def clean(self):
        cleaned_data = super().clean()
        semester = cleaned_data.get("semester")
        status = cleaned_data.get("status")

        if status != "demo" and semester:
            import re
            if not re.match(r"^\d{4}-(SS|WS)$", semester):
                self.add_error("semester", "Semester must look like 2026-WS or 2026-SS.")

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
