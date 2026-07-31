from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth import get_csrf_token, get_session_user_id, verify_csrf_token
from app.database import SessionLocal, engine
from app.models import Base, PrivacyConsent


def _migrate_points_to_percentage() -> None:
    """One-time startup migration: convert old points column to percentage.

    This handles the case where the database has been restored with an older
    schema that still carries ``points`` (integer) but our model now expects
    ``percentage`` (float).  The function is fully idempotent — safe to run on
    every startup and also safe to co-exist with the Alembic migration.
    """
    # Divisors: maps test running_number -> max points for that test
    POINT_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    db = SessionLocal()
    try:
        # Check if old `points` column exists
        columns = [row[0] for row in db.execute(
            text("PRAGMA table_info(test_results)")
        ).fetchall()]

        if "points" not in columns:
            return  # Nothing to do — either already migrated or clean DB

        # Ensure the `percentage` column exists
        if "percentage" not in columns:
            db.execute(text(
                "ALTER TABLE test_results ADD COLUMN percentage REAL"
            ))
            db.commit()

        # Convert existing data
        rows = db.execute(text("""
            SELECT tr.id, tr.points, t.running_number
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t ON t.id = reg.test_id
            WHERE tr.points IS NOT NULL
        """)).fetchall()

        for row in rows:
            result_id, points, running_number = row
            if running_number not in POINT_DIVISORS:
                print(
                    f"WARNING: test_result id={result_id} has test number "
                    f"{running_number} (outside 1-6) — leaving unconverted"
                )
                continue

            divisor = POINT_DIVISORS[running_number]
            percentage = (points / divisor) * 100.0

            if percentage < 0 or percentage > 100:
                print(
                    f"WARNING: test_result id={result_id} points={points} "
                    f"(test #{running_number}, divisor {divisor}) converts to "
                    f"{percentage}% — outside 0-100 range"
                )

            db.execute(
                text("UPDATE test_results SET percentage = :pct WHERE id = :id"),
                {"pct": percentage, "id": result_id},
            )

        db.commit()
        print(f"Migrated {len(rows)} test result(s) from points to percentage")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# Run startup migration before creating tables
_migrate_points_to_percentage()

# Create tables on startup (for dev; migrations handle prod)
Base.metadata.create_all(bind=engine)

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
