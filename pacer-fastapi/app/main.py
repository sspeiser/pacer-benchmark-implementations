from __future__ import annotations

import os
from pathlib import Path

from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware

from alembic import command
from app.auth import get_csrf_token, get_session_user_id, verify_csrf_token
from app.database import SessionLocal, engine
from app.models import Base, PrivacyConsent

BASE_DIR = Path(__file__).parent


def _run_migrations() -> None:
    """Bring the database up to head on startup (idempotent)."""
    cfg = Config(str(BASE_DIR.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR.parent / "alembic"))
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:  # pragma: no cover - surfaced, not fatal
        print(f"WARNING: automatic migration failed: {exc}")


_run_migrations()

# Create tables on startup (for dev; migrations handle prod)
Base.metadata.create_all(bind=engine)

app = FastAPI(title="Pacer", docs_url=None, redoc_url=None)

# Static files
app.mount("/static", StaticFiles(directory=str(BASE_DIR.parent / "static")), name="static")

# Templates
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


# --- Jinja2 custom filters ---

from datetime import datetime


def format_date(dt: datetime | None) -> str:
    if dt is None:
        return ""
    return dt.strftime("%d.%m.%Y")


def format_datetime(dt: datetime | None) -> str:
    if dt is None:
        return ""
    return dt.strftime("%d.%m.%Y %H:%M")


def date_input(dt: datetime | None) -> str:
    """Format a date/datetime for an HTML <input type="date"> value (YYYY-MM-DD)."""
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%d")


templates.env.filters["format_date"] = format_date
templates.env.filters["format_datetime"] = format_datetime
templates.env.filters["date_input"] = date_input

# Expose to templates globally
templates.env.globals["now"] = datetime.utcnow


def get_active_instructor_runs(user_id: int, course_id: int):
    """Get active course runs where user is the assigned instructor."""
    from app.database import SessionLocal
    from app.models import CourseRun

    db = SessionLocal()
    try:
        return (
            db.query(CourseRun)
            .filter(
                CourseRun.course_id == course_id,
                CourseRun.instructor_id == user_id,
                CourseRun.status == "active",
            )
            .order_by(CourseRun.start_date)
            .all()
        )
    finally:
        db.close()


templates.env.globals["get_active_instructor_runs"] = get_active_instructor_runs


# --- Middleware ---

# Paths that don't require auth
PUBLIC_PATHS = {"/accounts/login", "/legal/privacy", "/legal/impressum", "/legal/consent"}
PUBLIC_PREFIXES = ("/static/", "/accounts/login", "/legal/")


class AuthConsentMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path

        # Always allow public paths and static files
        if any(path.startswith(prefix) for prefix in PUBLIC_PREFIXES) or path in PUBLIC_PATHS:
            return await call_next(request)

        # Check session
        user_id = get_session_user_id(request)
        if not user_id:
            return RedirectResponse(url=f"/accounts/login?next={path}", status_code=302)

        # Check privacy consent (via cookie or DB)
        consent_cookie = request.cookies.get("consent_given")
        if not consent_cookie:
            db = SessionLocal()
            try:
                consent = db.query(PrivacyConsent).filter(PrivacyConsent.user_id == user_id).first()
                if not consent:
                    return RedirectResponse(url=f"/legal/privacy?next={path}", status_code=302)
            finally:
                db.close()

        return await call_next(request)


app.add_middleware(AuthConsentMiddleware)


# --- Include routers ---

from app.routers import accounts, courses, instructor, legal  # noqa: E402

app.include_router(accounts.router)
app.include_router(courses.router)
app.include_router(instructor.router)
app.include_router(legal.router)


# --- Root redirect ---

@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/courses/", status_code=302)


# --- Make templates and helpers available to routers ---

def get_templates() -> Jinja2Templates:
    return templates
