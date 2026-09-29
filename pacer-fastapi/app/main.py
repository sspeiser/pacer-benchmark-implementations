from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth import get_csrf_token, get_session_user_id, verify_csrf_token
from app.database import SessionLocal, engine
from app.models import Base, PrivacyConsent

# Create tables on startup (for dev; migrations handle prod)
Base.metadata.create_all(bind=engine)


def _ensure_course_run_identity_columns() -> None:
    """Startup safety net mirroring migration 003.

    If the database still predates the course-run identity columns (i.e. the
    migration has not been run), add them and assign each run a status that is
    a pure function of its end date: "completed" if the offering period has
    already ended, otherwise "active". Identity attributes stay unset.
    No-op when the migration has already been applied, and on non-SQLite or
    fresh databases where the columns already exist.
    """
    from datetime import date

    from sqlalchemy import inspect, text

    if engine.dialect.name != "sqlite":
        return
    inspector = inspect(engine)
    if not inspector.has_table("course_runs"):
        return
    columns = {c["name"] for c in inspector.get_columns("course_runs")}
    missing = [
        ("semester", "VARCHAR(10)"),
        ("study_program", "VARCHAR(20)"),
        ("course_level", "VARCHAR(20)"),
        ("instructor_id", "INTEGER"),
        ("status", "VARCHAR(20)"),
    ]
    missing = [(name, coltype) for name, coltype in missing if name not in columns]
    if not missing:
        return
    with engine.begin() as conn:
        for name, coltype in missing:
            conn.execute(text(f"ALTER TABLE course_runs ADD COLUMN {name} {coltype}"))
        if "status" in dict(missing):
            conn.execute(
                text(
                    "UPDATE course_runs "
                    "SET status = CASE WHEN end_date < :today THEN 'completed' ELSE 'active' END"
                ),
                {"today": date.today().isoformat()},
            )


_ensure_course_run_identity_columns()

BASE_DIR = Path(__file__).parent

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

# Expose to templates globally
templates.env.globals["now"] = datetime.utcnow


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
