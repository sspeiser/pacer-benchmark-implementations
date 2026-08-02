"""
Forms for the courses app.

This module contains Django forms for handling user input
in course management views.
"""



import re

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import CourseRun, CourseUser

SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


class CourseRunForm(forms.ModelForm):
    """
    Create/edit form for a course run's identity and schedule.

    The instructor candidates are every staff user together with every
    instructor of the course. The semester format is enforced for every
    status except Demo.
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
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.course = course

        self.fields["semester"].required = False
        self.fields["study_program"].required = False
        self.fields["course_level"].required = False
        self.fields["instructor"].required = False
        self.fields["status"].required = False
        self.fields["weeks"].required = False
        self.fields["excluded_weeks"].required = False
        self.fields["test_date_count"].required = False

        user_model = get_user_model()
        candidates = Q(is_staff=True)
        if course is not None:
            candidates |= Q(
                course_users__course=course, course_users__is_instructor=True
            )
        if self.instance and self.instance.instructor_id:
            candidates |= Q(pk=self.instance.instructor_id)
        self.fields["instructor"].queryset = (
            user_model.objects.filter(candidates).distinct().order_by("username")
        )
        self.fields["instructor"].label_from_instance = lambda user: user.username

    def clean(self):
        cleaned = super().clean()

        status = cleaned.get("status") or CourseRun.Status.ACTIVE
        cleaned["status"] = status

        semester = (cleaned.get("semester") or "").strip()
        cleaned["semester"] = semester
        # An unset semester is "Needs review", not a format violation. Only a
        # non-empty semester must match the format, and only when not a Demo run.
        if (
            status != CourseRun.Status.DEMO
            and semester
            and not SEMESTER_PATTERN.match(semester)
        ):
            self.add_error(
                "semester", "Semester must look like 2026-WS or 2026-SS."
            )

        if cleaned.get("weeks") in (None, ""):
            cleaned["weeks"] = 12
        if cleaned.get("test_date_count") in (None, ""):
            cleaned["test_date_count"] = 6
        if cleaned.get("excluded_weeks") in (None, ""):
            cleaned["excluded_weeks"] = []

        return cleaned


class AddRegistrationForm(forms.Form):
    """
    Form for adding a walk-in registration or changing an existing one.

    Two selects: participant and test.  The test defaults to the chosen
    participant's next not-yet-passed test so that "no-op" selection is a valid
    choice (register them for what they should be doing).
    """

    participant = forms.ChoiceField(
        label="Participant",
    )
    test = forms.ChoiceField(
        label="Test",
        required=False,
    )

    def __init__(self, *args, course=None, user=None, **kwargs):
        super().__init__(*args, **kwargs)

        from .models import Test

        participant_qs = (
            CourseUser.objects.filter(
                course=course, is_participant=True
            )
            .select_related("user")
            .order_by("user__username")
        )
        participants = [
            (cu.user_id, cu.user.username)
            for cu in participant_qs
        ]

        self.fields["participant"].choices = [("", "—")] + [
            (str(uid), uname) for uid, uname in participants
        ]
        self.fields["participant"].widget.attrs["id"] = "id_add_registration_participant"

        default_test_id = None
        if user is not None and course is not None:
            nxt = course.get_next_not_yet_passed_test(user)
            if nxt is not None:
                default_test_id = str(nxt.id)

        tests = Test.objects.filter(course=course).order_by("running_number")
        test_choices = [("", "—")] + [
            (str(t.id), t.title)
            for t in tests
        ]

        self.fields["test"].choices = test_choices
        self.fields["test"].widget.attrs["id"] = "id_add_registration_test"

        if default_test_id is not None:
            self.fields["test"].initial = default_test_id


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
