from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import inspect, text
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth import get_csrf_token, get_session_user_id, verify_csrf_token
from app.database import SessionLocal, engine
from app.models import Base, PrivacyConsent

logger = logging.getLogger(__name__)


def _ensure_score_column() -> None:
    """Startup migration: convert old 'points' column to 'score' percentage.

    Divisor mapping — test running_number -> max points:
        tests 1, 2, 4, 5 → 60; tests 3, 6 → 30.
    Idempotent — safe to call multiple times or when table already has 'score'.
    """
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    # Nothing to do if 'score' already exists
    if "score" in columns:
        return

    # Nothing to do if 'points' doesn't exist either (table is new or empty)
    if "points" not in columns:
        return

    logger.info("Converting test_results.points -> score (%) on startup")

    # Add 'score' Float column
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE test_results ADD COLUMN score FLOAT"))

        # Convert existing points to percentage using test running_number divisor
        results = conn.execute(
            text("""
                SELECT tr.id AS result_id, tr.points, t.running_number
                FROM test_results tr
                JOIN test_registrations tre ON tre.id = tr.test_registration_id
                JOIN tests t ON t.id = tre.test_id
                WHERE tr.points IS NOT NULL
            """)
        ).fetchall()

        point_scale = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

        for result_id, points, running_number in results:
            if running_number not in point_scale:
                logger.warning(
                    "Unconverted result id=%s: points=%s, "
                    "test running_number=%s (no known scale)",
                    result_id, points, running_number,
                )
                continue

            divisor = point_scale[running_number]
            percentage = (points / divisor) * 100.0

            conn.execute(
                text("UPDATE test_results SET score = :score WHERE id = :id"),
                {"score": percentage, "id": result_id},
            )

            if percentage < 0 or percentage > 100:
                logger.warning(
                    "Out-of-range conversion result id=%s: "
                    "points=%s, test #%s -> %s%% (not clamped)",
                    result_id, points, running_number, percentage,
                )

        # Drop old 'points' column — SQLite needs table recreation for this
        conn.execute(text("ALTER TABLE test_results DROP COLUMN points"))

    logger.info("Migration complete.")


# Create tables on startup (for dev; migrations handle prod)
Base.metadata.create_all(bind=engine)

# Ensure score column exists and data is converted
_ensure_score_column()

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
