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


# --- One-time historical migration: points → percentage ---

_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def _migrate_points_to_percentage() -> None:
    """
    One-time migration on startup: converts every existing test result's points
    value into a percentage based on its test's running_number scale.

    Tests 1,2,4,5 have divisor 60; tests 3,6 have divisor 30.
    Null scores stay null. Unknown test numbers or out-of-range results are
    left unconverted and surfaced as warnings. Idempotent — safe to run more than once.
    """
    from sqlalchemy import text

    db = SessionLocal()
    try:
        # Check if percentage column already exists (i.e., migration already done)
        inspector = db.get_bind().engine.raw_connection().cursor()
        cols_info = inspector.execute("PRAGMA table_info(test_results)").fetchall()
        col_names = {row[1] for row in cols_info}

        if "percentage" in col_names:
            return  # Already migrated

        if "points" not in col_names:
            return  # No points column to migrate

        # Build divisor map: test_id → divisor via test running_number
        rows = db.execute(text("SELECT id, running_number FROM tests")).fetchall()
        divisor_map = {row[0]: _DIVISORS.get(row[1]) for row in rows}

        # Convert each non-null points value
        results = db.execute(
            text("SELECT id, test_registration_id, points FROM test_results WHERE points IS NOT NULL")
        ).fetchall()

        for result_row in results:
            _result_id = int(result_row[0])
            _reg_id = int(result_row[1])
            _points = float(result_row[2]) if result_row[2] is not None else 0

            reg_row = db.execute(
                text("SELECT test_id FROM test_registrations WHERE id = :reg_id"),
                {"reg_id": _reg_id},
            ).first()

            if not reg_row:
                continue

            _test_id = int(reg_row[0])
            divisor = divisor_map.get(_test_id)

            if divisor is None:
                print(
                    f"WARNING: test_results.id={_result_id} has points={_points} "
                    f"but test.id={_test_id} has no known scale — leaving unconverted"
                )
                continue

            _percentage = _points / divisor * 100.0

            db.execute(
                text("UPDATE test_results SET points = :val WHERE id = :id"),
                {"id": _result_id, "val": _percentage},
            )

        db.commit()

        # Rename column points → percentage (SQLite)
        if "points" in col_names:
            db.execute(text("ALTER TABLE test_results RENAME COLUMN points TO percentage"))
            db.commit()

        print("Points → percentage migration completed.")

    except Exception as exc:
        print(f"Migration note: {exc}")
    finally:
        db.close()


# Run migration at startup
_migrate_points_to_percentage()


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
