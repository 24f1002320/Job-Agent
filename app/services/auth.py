"""Lightweight HMAC-signed session authentication and CSRF protection.

Used to protect state-changing approval POST actions without requiring external auth services.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from fastapi import Request

from app.config import get_settings

SESSION_COOKIE_NAME = "cp_session"
SESSION_TTL_SECONDS = 60 * 60 * 8  # 8 hours


def _sign(payload_b64: str) -> str:
    secret = get_settings().secret_key.encode("utf-8")
    return hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()


def verify_credentials(username: str, password: str) -> bool:
    """Constant-time verification against configured local auth credentials."""
    settings = get_settings()
    user_ok = hmac.compare_digest(username or "", settings.approval_auth_username)
    pass_ok = hmac.compare_digest(password or "", settings.approval_auth_password)
    return user_ok and pass_ok


def create_session_cookie_value(username: str) -> tuple[str, str]:
    """Create a signed session cookie value and its bound CSRF token."""
    csrf_token = secrets.token_urlsafe(32)
    payload = {
        "u": username,
        "csrf": csrf_token,
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = _sign(payload_b64)
    return f"{payload_b64}.{sig}", csrf_token


def get_session(request: Request) -> dict | None:
    """Return validated session dict {u, csrf, exp} or None if invalid/expired."""
    cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if not cookie or "." not in cookie:
        return None
    payload_b64, sig = cookie.rsplit(".", 1)
    expected_sig = _sign(payload_b64)
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8"))
    except Exception:
        return None
    if int(data.get("exp", 0)) < int(time.time()):
        return None
    return data


def verify_csrf(session: dict | None, submitted_csrf: str) -> bool:
    """Constant-time CSRF token validation bound to the active user session."""
    if not session:
        return False
    expected = str(session.get("csrf", ""))
    return bool(expected) and hmac.compare_digest(expected, submitted_csrf or "")
