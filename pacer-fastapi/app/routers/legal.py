from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import get_csrf_token, get_session_user_id, verify_csrf_token
from app.database import get_db
from app.models import PrivacyConsent

router = APIRouter(prefix="/legal", tags=["legal"])


def _templates() -> Jinja2Templates:
    from app.main import get_templates

    return get_templates()


@router.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request, next: str = "/courses/"):
    csrf_token = get_csrf_token(request)
    user_id = get_session_user_id(request)
    return _templates().TemplateResponse(
        request,
        "legal/privacy.html",
        {"request": request, "next": next, "csrf_token": csrf_token, "user_id": user_id},
    )


@router.get("/impressum", response_class=HTMLResponse)
def impressum(request: Request):
    return _templates().TemplateResponse(
        request,
        "legal/impressum.html",
        {"request": request},
    )


@router.post("/consent")
async def consent(
    request: Request,
    next: str = Form(default="/courses/"),
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    user_id = get_session_user_id(request)

    if user_id and verify_csrf_token(request, csrf_token):
        # Save consent to DB
        existing = db.query(PrivacyConsent).filter(PrivacyConsent.user_id == user_id).first()
        if not existing:
            ip = request.client.host if request.client else None
            consent_record = PrivacyConsent(
                user_id=user_id,
                consent_given_at=datetime.utcnow(),
                policy_version="2026-03-v1",
                ip_address=ip,
            )
            db.add(consent_record)
            db.commit()

    redirect = RedirectResponse(url=next, status_code=302)
    # Set consent cookie (1 year)
    redirect.set_cookie("consent_given", "1", max_age=86400 * 365, httponly=True, samesite="lax")
    return redirect
