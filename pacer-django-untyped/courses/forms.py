from django import forms
from django.core.exceptions import ValidationError


class CourseRunForm(forms.Form):
    """
    Form for creating and editing course runs.
    """

    title = forms.CharField(
        max_length=255,
        label="Title",
        help_text="e.g., '2026-WS_BIF_PRO-1'",
    )
    semester = forms.CharField(
        max_length=10,
        required=False,
        label="Semester",
        help_text="Format: YYYY-WS or YYYY-SS (e.g., 2026-WS)",
    )
    study_program = forms.ChoiceField(
        choices=[("", "---------"), ("BIF", "BIF"), ("BWI", "BWI")],
        required=False,
        label="Study program",
    )
    course_level = forms.ChoiceField(
        choices=[("", "---------"), ("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
        required=False,
        label="Course level",
    )
    instructor = forms.ModelChoiceField(
        queryset=None,  # Will be set in __init__
        required=False,
        empty_label="---------",
        label="Instructor",
    )
    status = forms.ChoiceField(
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
        label="Status",
    )
    start_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        label="Start date",
    )
    end_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        label="End date",
    )
    weeks = forms.IntegerField(initial=12, min_value=1, max_value=52, label="Weeks")
    excluded_weeks = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g., 3, 7, 14"}),
        help_text="Comma-separated week numbers to exclude",
        label="Excluded weeks",
    )
    test_date_count = forms.IntegerField(
        initial=6, min_value=0, max_value=30, label="Test date count"
    )

    def __init__(self, *args, **kwargs):
        from django.contrib.auth import get_user_model

        self.course = kwargs.pop("course", None)
        super().__init__(*args, **kwargs)

        if self.course:
            user_model = get_user_model()

            # Get instructor user IDs from the course's CourseUser records with is_instructor=True
            instructor_ids = list(
                self.course.course_users.filter(is_instructor=True).values_list(
                    "user_id", flat=True
                )
            )

            from django.db.models import Q

            self.fields["instructor"].queryset = user_model.objects.filter(
                Q(is_staff=True) | Q(id__in=instructor_ids)
            ).order_by("username")

    def clean(self):
        """Validate form as a whole, including semester format check for Demo runs."""
        cleaned_data = super().clean()

        semester = cleaned_data.get("semester", "").strip() if cleaned_data.get("semester") else ""
        status = cleaned_data.get("status", "")

        # Demo runs are exempt from the semester format rule
        if status == "demo":
            return cleaned_data

        import re

        pattern = r"^\d{4}-(SS|WS)$"
        if semester and not re.match(pattern, semester):
            self.add_error("semester", ValidationError("Semester must look like 2026-WS or 2026-SS."))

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
