from __future__ import annotations

import os
import re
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


templates.env.filters["format_date"] = format_date
templates.env.filters["format_datetime"] = format_datetime
templates.env.filters["capitalize_first"] = lambda s: s[:1].upper() + s[1:] if s else ""
templates.env.filters["capitalize"] = lambda s: str(s).capitalize() if s else ""

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

# Expose to templates globally
templates.env.globals["now"] = datetime.utcnow
templates.env.globals["is_valid_semester"] = lambda s: bool(SEMESTER_RE.fullmatch(s)) if s else False


def _slug_from_path(path: str) -> str | None:
    """Extract the course slug from a URL path like /courses/<slug>/..."""
    prefix = "/courses/"
    if not path.startswith(prefix):
        return None
    rest = path[len(prefix):]
    if "/" in rest:
        return rest.split("/")[0]
    return rest


def _active_section(request_path: str, course_slug: str) -> str:
    """Return which instructor-section link should be active."""
    if not course_slug:
        return ""

    base = f"/courses/{course_slug}/instructor"

    # Dashboard
    if request_path == f"{base}":
        return "dashboard"

    # Course runs list (no further path after courseruns)
    cr_base = f"{base}/courseruns"
    if request_path == cr_base or request_path == cr_base + "/":
        return "courseruns_list"

    # Run-specific pages (overview, testdates, schedule, enrollments, edit, etc.)
    if request_path.startswith(f"{base}/courseruns/"):
        segment = request_path[len(f"{base}/courseruns/"):]
        if "/" not in segment:
            return "courseruns_list"

    # Access requests
    if f"{base}/requests" == request_path or (f"{base}/requests/" == request_path):
        return "access_requests"

    # Participants
    if f"{base}/participants" == request_path or (f"{base}/participants/" == request_path):
        return "participants"

    return ""


templates.env.globals["_active_section"] = _active_section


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
