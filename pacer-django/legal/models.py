"""
Legal models for Pacer.

This module defines models for legal compliance:
- PrivacyConsent: Tracks user consent to privacy policy
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class PrivacyConsent(models.Model):
    """
    Records user consent to the privacy policy.

    Created when a user explicitly agrees to the privacy policy,
    typically during LTI-based account creation.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="privacy_consent",
    )
    consent_given_at = models.DateTimeField(auto_now_add=True)
    policy_version = models.CharField(
        max_length=50,
        default="2026-03-v1",
        help_text="Version of the privacy policy agreed to",
    )
    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
        help_text="IP address at time of consent",
    )

    class Meta:
        db_table = "privacy_consents"
        verbose_name = "Privacy Consent"
        verbose_name_plural = "Privacy Consents"

    def __str__(self) -> str:
        return f"{self.user.email} - v{self.policy_version} @ {self.consent_given_at}"
