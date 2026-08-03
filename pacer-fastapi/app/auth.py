from __future__ import annotations

import json
import os

from fastapi import Request, Response
from itsdangerous import URLSafeTimedSerializer

SESSION_SECRET = os.getenv("SESSION_SECRET", "dev-secret-change-in-prod")
serializer = URLSafeTimedSerializer(SESSION_SECRET)
COOKIE_NAME = "session"
FLASH_COOKIE_NAME = "flash"


def create_session(response: Response, user_id: int) -> None:
    token = serializer.dumps({"user_id": user_id})
    response.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax")


def get_session_user_id(request: Request) -> int | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        data = serializer.loads(token, max_age=86400 * 30)  # 30 day sessions
        return data.get("user_id")
    except Exception:
        return None


def delete_session(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME)


# --- Flash messages stored in a signed cookie ---

def add_flash(response: Response, request: Request, message: str, category: str = "info") -> None:
    """Append a flash message to the flash cookie."""
    existing = _read_flash_cookie(request)
    # When several flashes are added to the same response, each call must see
    # the ones already queued, not just the request's original cookie. Keep a
    # running list on the request scope so earlier messages are not overwritten.
    pending = request.scope.get("_pending_flash")
    if pending is not None:
        existing = existing + pending
    existing.append({"type": category, "message": message})
    token = serializer.dumps(existing)
    response.set_cookie(FLASH_COOKIE_NAME, token, httponly=True, samesite="lax")
    request.scope["_pending_flash"] = existing


def get_and_clear_flash(request: Request, response: Response) -> list[dict]:
    """Read flash messages and schedule cookie deletion."""
    messages = _read_flash_cookie(request)
    if messages:
        # The injected ``response`` is discarded when a route returns a
        # ``TemplateResponse`` directly, so flag the request for a middleware
        # to clear the cookie on the actual response.
        request.scope["_flash_consumed"] = True
        response.delete_cookie(FLASH_COOKIE_NAME)
    return messages


def _read_flash_cookie(request: Request) -> list[dict]:
    token = request.cookies.get(FLASH_COOKIE_NAME)
    if not token:
        return []
    try:
        data = serializer.loads(token, max_age=86400)
        if isinstance(data, list):
            return data
        return []
    except Exception:
        return []


# --- CSRF token ---

def get_csrf_token(request: Request) -> str:
    """Generate a CSRF token tied to the session cookie."""
    session_token = request.cookies.get(COOKIE_NAME, "anonymous")
    # Use a second salt for CSRF so it can't be reused as a session token
    return serializer.dumps(session_token, salt="csrf")


def verify_csrf_token(request: Request, token: str) -> bool:
    """Verify a CSRF token."""
    session_token = request.cookies.get(COOKIE_NAME, "anonymous")
    try:
        expected = serializer.loads(token, salt="csrf", max_age=86400)
        return expected == session_token
    except Exception:
        return False
