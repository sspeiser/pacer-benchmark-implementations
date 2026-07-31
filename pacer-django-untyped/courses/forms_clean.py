"""Forms for the courses app - instructor views only."""

import re
from django import forms


class CourseRunForm(forms.Form):
    """Base form with common fields except instructor (dynamically populated)."""

    semester = forms.CharField(
        label="Semester", max_length=20, required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g., 2026-WS"})
    )

