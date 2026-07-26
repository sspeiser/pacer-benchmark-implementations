from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import inspect as sa_inspect, text
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth import get_csrf_token, get_session_user_id, verify_csrf_token
from app.database import SessionLocal, engine
from app.models import Base, PrivacyConsent

logger = logging.getLogger(__name__)

# Divisor map for converting legacy points to percentage (per test running_number)
_POINTS_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _ensure_points_to_score_migration() -> None:
    """Ensure legacy ``points`` values are converted to percentage scores.

    This runs on startup so conversion happens regardless of whether
    the Alembic migration was applied (e.g., when autogenerate produces
    a schema-only migration).  It is idempotent — safe to run more than once.
    """
    conn = engine.connect()
    inspector = sa_inspect(conn)

    try:
        columns = {c["name"] for c in inspector.get_columns("test_results")}
    except Exception:
        return

    # If old ``points`` column still exists, let Alembic handle the structural change
    if "points" in columns:
        return

    # score column exists — check whether data conversion was already done by
    # looking for a flag row in alembic_version or by checking the revision chain.
    if _score_conversion_already_done(conn):
        return

    # Convert raw points to percentages
    _convert_raw_points_to_percentages(conn)

    # Mark as done so we don't double-convert on next startup
    _mark_score_conversion_done(conn)


def _score_conversion_already_done(conn) -> bool:
    """Check whether the data conversion has already been applied."""
    try:
        row = conn.execute(
            text("SELECT 1 FROM alembic_version WHERE version_num = '002'")
        ).fetchone()
        if row:
            return True

        # Also check via a helper flag table that may have been created by Alembic
        # or the startup migration itself.
        try:
            rows = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='migration_flags'")
            ).fetchall()
        except Exception:
            rows = []

        if not rows:
            return False

        flag = conn.execute(
            text("SELECT value FROM migration_flags WHERE key = 'points_to_score_converted'")
        ).fetchone()
        return flag is not None

    except Exception:
        return False


def _mark_score_conversion_done(conn) -> None:
    """Persist a flag so we don't re-convert on next startup."""
    try:
        # Create helper table if it doesn't exist
        conn.execute(
            text(
                """\
                CREATE TABLE IF NOT EXISTS migration_flags (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """\
                INSERT OR IGNORE INTO migration_flags (key, value) VALUES ('points_to_score_converted', '1')
                """
            )
        )
        conn.commit()
    except Exception:
        pass  # Non-critical flag — better to occasionally re-convert than crash


def _convert_raw_points_to_percentages(conn) -> None:
    """Convert all scores that are still stored as raw points to percentages."""
    results = conn.execute(
        text(
            """\
            SELECT tr.id, tr.score, t.running_number
              FROM test_results tr
              JOIN test_registrations reg ON reg.id = tr.test_registration_id
              JOIN tests t ON t.id = reg.test_id
             WHERE tr.score IS NOT NULL
            """
        )
    ).fetchall()

    for result_row in results:
        rid, raw_score, running_number = result_row
        divisor = _POINTS_DIVISORS.get(running_number)
        if divisor is None:
            logger.warning(
                "Result %d on test #%d has no known scale — left as-is (%.2f)",
                rid,
                running_number,
                raw_score,
            )
            continue

        new_score = raw_score / divisor * 100.0
        conn.execute(
            text("UPDATE test_results SET score = :score WHERE id = :id"),
            {"score": new_score, "id": rid},
        )
        logger.info(
            "Converted result %d: %.2f → %.2f%% (test #%d)",
            rid,
            raw_score,
            new_score,
            running_number,
        )

    conn.commit()


# Create tables on startup (for dev; migrations handle prod)
Base.metadata.create_all(bind=engine)
_ensure_points_to_score_migration()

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
