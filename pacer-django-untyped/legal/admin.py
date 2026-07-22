from django.contrib import admin

from .models import PrivacyConsent


@admin.register(PrivacyConsent)
class PrivacyConsentAdmin(admin.ModelAdmin):
    list_display = ["user", "policy_version", "consent_given_at", "ip_address"]
    list_filter = ["policy_version", "consent_given_at"]
    search_fields = ["user__email", "user__username"]
    raw_id_fields = ["user"]
    readonly_fields = ["consent_given_at"]
