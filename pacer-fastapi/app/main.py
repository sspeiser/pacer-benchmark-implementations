from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth import FLASH_COOKIE_NAME, get_session_user_id
from app.database import DATABASE_URL, SessionLocal, engine
from app.models import Base, Course, CourseRun, PrivacyConsent

BASE_DIR = Path(__file__).parent


def _run_migrations() -> None:
    """Apply pending Alembic migrations on startup.

    This makes the one-time points -> percentage conversion apply automatically
    even when the standard ``alembic upgrade head`` command is not run out of
    band. It is idempotent: Alembic tracks applied revisions, so running it
    against an already-migrated database is a no-op.
    """
    from alembic.config import Config

    from alembic import command

    cfg = Config(str(BASE_DIR.parent / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    command.upgrade(cfg, "head")


# Apply migrations before anything queries the schema (fresh or legacy DBs both
# end up with the current shape), then create any tables not covered by
# migrations for dev convenience.
_run_migrations()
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

# Expose to templates globally
templates.env.globals["now"] = datetime.utcnow


def instructor_active_runs(request: Request, course: Course, user) -> list[CourseRun]:
    """Active course runs the given user is the assigned instructor of.

    Used by the course sidebar to offer a direct entry per run. Reads from the
    request-scoped DB session so it never opens a second connection; on pages
    without a session it degrades to an empty list.
    """
    db = getattr(request.state, "db", None)
    if db is None:
        return []
    return (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == course.id,
            CourseRun.instructor_id == user.id,
            CourseRun.status == "active",
        )
        .order_by(CourseRun.start_date, CourseRun.id)
        .all()
    )


templates.env.globals["instructor_active_runs"] = instructor_active_runs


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


class FlashCleanupMiddleware(BaseHTTPMiddleware):
    """Clear the flash cookie on the actual response after it is consumed."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if request.scope.get("_flash_consumed"):
            response.delete_cookie(FLASH_COOKIE_NAME)
        return response


app.add_middleware(FlashCleanupMiddleware)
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
