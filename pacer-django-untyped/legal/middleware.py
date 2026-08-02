"""
Consent enforcement middleware for Pacer.

Redirects authenticated users without a current-version consent to the consent page.
"""

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect

from legal.models import PrivacyConsent

_BYPASS_PREFIXES: list[str] = ["/admin/", "/legal/", "/accounts/", "/logout/"]


class ConsentRequiredMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if self._needs_consent(request):
            return redirect(f"/legal/privacy?next={request.path}")
        return self.get_response(request)

    def _needs_consent(self, request: HttpRequest) -> bool:
        if not request.user.is_authenticated:
            return False
        if any(request.path.startswith(p) for p in _BYPASS_PREFIXES):
            return False
        return not PrivacyConsent.objects.filter(
            user=request.user,
            policy_version=settings.PRIVACY_POLICY_VERSION,
        ).exists()
