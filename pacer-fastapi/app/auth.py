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
    """Append a flash message to the flash cookie.

    A route may call this several times on the same response (e.g. one error
    and one success message for the same submission). Each call sets the flash
    cookie on the response, so later calls must merge with the messages earlier
    calls already queued there — otherwise the last call would overwrite the
    earlier ones.
    """
    existing = _read_flash_cookie(request)
    existing.extend(_read_flash_from_response(response))
    existing.append({"type": category, "message": message})
    token = serializer.dumps(existing)
    # Drop any flash cookie already queued on this response so the merged
    # cookie below is the response's single Set-Cookie header for it.
    response.raw_headers[:] = [
        (key, value)
        for (key, value) in response.raw_headers
        if not (
            key.lower() == b"set-cookie"
            and value.decode("latin-1").lstrip().lower().startswith(FLASH_COOKIE_NAME + "=")
        )
    ]
    response.set_cookie(FLASH_COOKIE_NAME, token, httponly=True, samesite="lax")


def _read_flash_from_response(response: Response) -> list[dict]:
    """Flash messages already queued on the response's Set-Cookie headers."""
    from urllib.parse import unquote

    for key, value in response.raw_headers:
        if key.lower() != b"set-cookie":
            continue
        header = value.decode("latin-1").lstrip()
        prefix = FLASH_COOKIE_NAME + "="
        if not header.lower().startswith(prefix):
            continue
        raw_value = header[len(prefix):].split(";", 1)[0]
        try:
            data = serializer.loads(unquote(raw_value), max_age=86400)
        except Exception:
            continue
        if isinstance(data, list):
            return data
    return []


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
