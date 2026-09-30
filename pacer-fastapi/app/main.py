from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth import get_session_user_id
from app.database import SessionLocal, engine
from app.models import Base, PrivacyConsent

# Create tables on startup (for dev; migrations handle prod)
Base.metadata.create_all(bind=engine)

BASE_DIR = Path(__file__).parent

app = FastAPI(title="Pacer", docs_url=None, redoc_url=None)

# Static files
app.mount("/static", StaticFiles(directory=str(BASE_DIR.parent / "static")), name="static")

# Templates
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


# --- Jinja2 custom filters ---


def format_date(dt: datetime | None) -> str:
    if dt is None:
        return ""
    return dt.strftime("%d.%m.%Y")


def format_datetime(dt: datetime | None) -> str:
    if dt is None:
        return ""
    return dt.strftime("%d.%m.%Y %H:%M")


def format_number(value: float | int | None) -> str:
    """Render a score without trailing .0 (85.0 -> "85", 75.5 -> "75.5")."""
    if value is None:
        return ""
    return format(float(value), ".10g")


templates.env.filters["format_date"] = format_date
templates.env.filters["format_datetime"] = format_datetime
templates.env.filters["format_number"] = format_number

# Expose to templates globally
templates.env.globals["now"] = datetime.utcnow


class ReqLog(BaseHTTPMiddleware):
    LOG: list = []

    async def dispatch(self, request, call_next):
        body = b""
        if request.method in ("POST", "PUT", "PATCH"):
            body = await request.body()
        resp = await call_next(request)
        try:
            entry = f"{request.method} {request.url.path} -> {resp.status_code}"
            if body:
                entry += " | " + body.decode(errors="replace")[:1500]
            self.LOG.append(entry)
            if len(self.LOG) > 4000:
                del self.LOG[:2000]
            try:
                with open("/tmp/reqlog.txt", "a") as f:
                    f.write(entry + "\n")
            except Exception:
                pass
        except Exception:
            pass
        return resp


app.add_middleware(ReqLog)


@app.get("/__reqlog", include_in_schema=False)
async def _reqlog() -> str:
    return "\n".join(ReqLog.LOG[-4000:])


@app.post("/__reqlog/clear", include_in_schema=False)
async def _reqlog_clear() -> str:
    ReqLog.LOG.clear()
    return "cleared"

# Paths that don't require auth
PUBLIC_PATHS = {"/accounts/login", "/legal/privacy", "/legal/impressum", "/legal/consent"}
PUBLIC_PREFIXES = ("/static/", "/accounts/login", "/legal/", "/__reqlog")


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
