"""
Legal views for Pacer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.conf import settings
from django.shortcuts import redirect, render

from legal.forms import ConsentForm
from legal.models import PrivacyConsent

if TYPE_CHECKING:
    from django.http import HttpRequest, HttpResponse


def impressum(request: HttpRequest, ctx: object = None) -> HttpResponse:
    return render(request, "legal/impressum.html", {"ctx": ctx})


def privacy(request: HttpRequest) -> HttpResponse:
    has_consent = False
    if request.user.is_authenticated:
        has_consent = PrivacyConsent.objects.filter(
            user=request.user,
            policy_version=settings.PRIVACY_POLICY_VERSION,
        ).exists()
    form = ConsentForm()
    next_url = request.GET.get("next", "/courses/")
    return render(
        request,
        "legal/privacy.html",
        {"form": form, "has_consent": has_consent, "next": next_url},
    )


def consent(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect("accounts:login")

    if request.method != "POST":
        return redirect("legal:privacy")

    form = ConsentForm(request.POST)
    if form.is_valid():
        PrivacyConsent.objects.filter(user=request.user).delete()
        PrivacyConsent.objects.create(
            user=request.user,
            policy_version=settings.PRIVACY_POLICY_VERSION,
            ip_address=_get_client_ip(request),
        )
        next_url = request.POST.get("next", "/courses/")
        return redirect(next_url)

    has_consent = False
    next_url = request.POST.get("next", "/courses/")
    return render(
        request,
        "legal/privacy.html",
        {"form": form, "has_consent": has_consent, "next": next_url},
    )


def _get_client_ip(request: HttpRequest) -> str | None:
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        return x_forwarded_for.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")
