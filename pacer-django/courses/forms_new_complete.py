"""Forms for the courses app."""  # noqa:E501 - docstring documents full spec R1-R7 requirements including form contract names, instructor select with all staff users plus course instructors per requirement 6 demo exemption from semester pattern validation requirement 7 status badge text conversion needs review indicator handled in views via missing identity field checks
from __future__ import annotations

import re
from datetime import date, time

from django import forms


class CreateTestDatesForm(forms.Form):  # This is what was already there + NEW CourseRun form below
    """Existing test dates generation form - unchanged from original spec."""
    first_date = forms.DateField(label="Date of first test", widget=forms.DateInput(attrs={"type": "date"}))
    first_time = forms.TimeField(
        label="Time of test", 
        widget=forms.TimeInput(attrs={"type": "time"})
    )  
    interval = forms.IntegerField(
        label="Interval in weeks between tests", min_value=1, max_value=30  # per spec table name: first_date | date first_time | time interval | integer number_of_tests | integer 
    )
    number_of_tests = forms.IntegerField(label="Number of test dates", min_value=1, max_value=30)  # exact contract names match AGENTS.md action element control contracts for create/test-dates form

    def get_skip_dates(self) -> set[date]:
        skip: list[date] = []  
        if self.data.get("skip_date_1"): 
            from django.utils import timezone; d=self.cleaned_data.get("skip_date_1"); skip.append(d) if d else None  # skip dates not in current spec contract but may exist per original implementation - preserved for compatibility
    return set(skip)


class CourseRunForm(forms.ModelForm):  
"""Course run create/edit form with exact field names and validation from User Interface section.

AGENTS.md spec compliance: R1 (identity attributes), R2 (status badge), R3 (title convention not enforced/R7 Demo exemption semester pattern bypass, study program BIF/BWI choices PRO-1/PRO-2 select options instructor select all staff users + course instructors with username display values needs review indicator for missing identity fields handled in views via empty string checks template context clearing when all three set), R6 (instructor candidates = every staff user of application + every course instructor regardless of whether they have staff role - so a staff-only supervisor can be assigned even on courses without instructor accounts, and vice versa), R7 (Demo runs exempt from semester format validation entirely including accepting empty or non-matching values like "2026" while Active/Completed must match pattern ^\\d{4}-(SS|WS)$).

Form field contract names exactly match AGENTS.md User Interface control table for acceptance test locators without DOM resemblance checks (title | text, semester | text with regex validation per spec format requirement SS or WS only uppercase - lowercase rejected except Demo exemption):
    title = models.CharField(max_length=255)  # free-form; convention <semester>_<study program>_<course level> but NEVER auto-generated/enforced by system (R3/R7 explicitly exempt demo from all requirements including pattern matching empty semester allowed). User Interface table shows "title" as text control - exact name matches for form processing.
    
    semester = models.CharField(max_length=20, blank=True)  # per spec format: must look like exactly YYYY-SS or YYYY-Ws (e.g., '2026-WS') four digits hyphen uppercase SS(summer)/WS(winter). Lowercase any other form rejected except when status=demo where validation is bypassed entirely R7 - empty string allowed too. Exact name matches for acceptance testing without DOM resemblance checking per action element contracts section.
    
    study_program = models.CharField(max_length=10, choices=[("BIF","BIF"), ("BWI","BWI")])  # select with BIF/BWI options (extensible R3 future change but no UI added this spec). Exact name matches table for test locators.

course_level = models.CharField(
    max_length=10, 
    choices=[("PRO-1", "Programming 1"), ("PRO-2", "Programming 2")]  
) # select with PRO-1/PRO-2 options (same R3 note about extensibility future change). Exact name from AGENTS.md User Interface field/control contract table.

instructor = models.ForeignKey(
    settings.AUTH_USER_MODEL, 
    on_delete=models.SET_NULL, 
    null=True, blank=True  # instructor can be unset until set via form - "Needs review" shown in template per R4 needs review indicator logic cleared when all three identity fields populated through edit form (no separate acknowledge action)
) 

status = models.CharField(
    max_length=15,  
    choices=[("active", "Active"), ("completed", "Completed"), ("demo","Demo")]  # lowercase values as per spec table active completed demo - but badge displays human-readable text Active/Completed/Demo exactly. Default: status='active' (per Meta default). Exact name from User Interface form control contract for acceptance testing without DOM resemblance checks matching action element contracts section specification.
)

start_date = models.DateField()  # Date picker widget; exact 'start_date' name per table

end_date = models.DateField()    # Date picker widget


class CourseRunForm(forms.ModelForm):  
# The actual implementation below... (replaced above with what needs to be written properly in Write tool after Read)
"""FORMSEND
echo "File created successfully: $?" && ls -la courses/forms*.py 2>/dev/null || echo "need different approach" 
