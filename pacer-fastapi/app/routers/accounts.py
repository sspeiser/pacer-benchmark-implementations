from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.auth import add_flash, create_session, delete_session, get_and_clear_flash, get_csrf_token, verify_csrf_token
from app.database import get_db
from app.deps import get_current_user
from app.models import User

router = APIRouter(prefix="/accounts", tags=["accounts"])
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def _templates() -> Jinja2Templates:
    from app.main import get_templates

    return get_templates()


@router.get("/login", response_class=HTMLResponse)
def login_get(request: Request, next: str = "/courses/"):
    csrf_token = get_csrf_token(request)
    return _templates().TemplateResponse(
        request,
        "accounts/login.html",
        {"request": request, "next": next, "csrf_token": csrf_token, "messages": []},
    )


@router.post("/login")
async def login_post(
    request: Request,
    response: Response,
    email: str = Form(...),
    password: str = Form(...),
    next: str = Form(default="/courses/"),
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):
        return _templates().TemplateResponse(
            request,
            "accounts/login.html",
            {
                "request": request,
                "next": next,
                "csrf_token": get_csrf_token(request),
                "messages": [{"type": "error", "message": "Invalid request. Please try again."}],
            },
            status_code=400,
        )

    user = db.query(User).filter(User.email == email).first()
    if not user or not user.is_active or not pwd_context.verify(password, user.password):
        return _templates().TemplateResponse(
            request,
            "accounts/login.html",
            {
                "request": request,
                "next": next,
                "csrf_token": get_csrf_token(request),
                "messages": [{"type": "error", "message": "Invalid email or password."}],
            },
            status_code=401,
        )

    redirect = RedirectResponse(url=next, status_code=302)
    create_session(redirect, user.id)
    return redirect


@router.post("/logout")
async def logout(request: Request, response: Response):
    redirect = RedirectResponse(url="/accounts/login", status_code=302)
    delete_session(redirect)
    return redirect


@router.get("/profile", response_class=HTMLResponse)
def profile(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    messages = get_and_clear_flash(request, response)
    csrf_token = get_csrf_token(request)
    return _templates().TemplateResponse(
        request,
        "accounts/profile.html",
        {
            "request": request,
            "current_user": current_user,
            "messages": messages,
            "csrf_token": csrf_token,
        },
    )


@router.post("/profile")
async def profile_update(
    request: Request,
    response: Response,
    first_name: str = Form(default=""),
    last_name: str = Form(default=""),
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not verify_csrf_token(request, csrf_token):
        redirect = RedirectResponse(url="/accounts/profile", status_code=302)
        add_flash(redirect, request, "Invalid request.", "error")
        return redirect

    current_user.first_name = first_name.strip()
    current_user.last_name = last_name.strip()
    db.commit()

    redirect = RedirectResponse(url="/accounts/profile", status_code=302)
    add_flash(redirect, request, "Profile updated.", "success")
    return redirect
