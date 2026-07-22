"""
Legal forms for Pacer.
"""

from __future__ import annotations

from django import forms


class ConsentForm(forms.Form):
    consent = forms.BooleanField(
        required=True,
        label="Ich stimme der Datenschutzerklärung zu",
        error_messages={
            "required": "Sie müssen der Datenschutzerklärung zustimmen, um fortzufahren."
        },
    )
