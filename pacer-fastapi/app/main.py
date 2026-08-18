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
from app.services.points_migration import convert_points_to_percentage

# Create tables on startup (for dev; migrations handle prod)
Base.metadata.create_all(bind=engine)


def _ensure_percentage_column() -> None:
    """Safety net for databases that predate the points->percentage migration.

    Only acts when the table still has the old `points` column and no
    `percentage` column yet. It is a no-op (and therefore idempotent) on any
    schema the Alembic migration has already produced.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if "test_results" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("test_results")}
    if "percentage" in columns or "points" not in columns:
        return

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE test_results ADD COLUMN percentage FLOAT"))
        convert_points_to_percentage(conn)

# Tables exist now; make sure historical test results are in their new shape.
_ensure_percentage_column()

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
