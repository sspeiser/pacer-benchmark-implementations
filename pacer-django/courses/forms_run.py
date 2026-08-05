"""
Forms for course run management (create/edit).

This module contains forms used in instructor views to manage 
course runs with identity attributes.
"""

from __future__ import annotations

import re

from datetime import date, time
from typing import Any

from django import forms


class CourseRunCreateForm(forms.Form):
    """
    Form for creating a new course run or editing an existing one.

    This form collects all identity attributes (semester, study program, 
    course level), instructor assignment, status, and scheduling details.
    
    Fields:
        title: Run identifier/title
        semester: YYYY-SS or YYYY-WS format (or blank for Demo runs)
        study_program: Study program selection
        course_level: Course level selection  
        instructor: User selecting run supervisor/instructor
        status: Active | Completed | Demo
        start_date: Run start date
        end_date: Run end date
    """

    title = forms.CharField(
        label="Title",
        max_length=255,
        help_text='e.g., "Spring 2026" or follow convention "<semester>_<study_program>_<course_level>"',
    )
    
    semester = forms.TextInput(
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    
    study_program = forms.ChoiceField(
        label="Study program",
        choices=[("BIF", "Business Informatics"), ("BWI", "Computer Sciences")],
        empty_label="",
    )

    course_level = forms.ChoiceField(
        label="Course level",
        choices=[("PRO-1", "Programming 1"), ("PRO-2", "Programming 2")],
        required=False,
    )

    instructor = forms.ChoiceField(
        label="Instructor / Supervisor",
        empty_label="",
        widget=forms.Select() if True else None,
    )

    status = forms.ChoiceField(
        label="Status",
        choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
        initial="active",
    )
    
    start_date = forms.DateField(
        label="Start date",
        required=True,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    end_date = forms.DateField(
        label="End date",  
        required=True,
        widget=forms.DateInput(attrs={"type": "date"}),
    )


class CourseRunEditForm(CourseRunCreateForm):
    """Extended form for editing existing runs."""
    
    pass
