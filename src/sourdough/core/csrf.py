"""Signed CSRF tokens and Origin/Referer verification for browser form routes."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from urllib.parse import urlsplit

from fastapi import Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from sourdough.core.config import get_settings
from sourdough.core.errors import forbidden

CSRF_FIELD = "csrf_token"
CSRF_HEADER = "x-csrf-token"
CSRF_MAX_AGE = 60 * 60 * 12  # 12 hours
_SESSION_COOKIE = "sourdough_session"


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="sourdough-csrf-v1")


def _subject(session_cookie: str | None) -> str:
    if not session_cookie:
        return "anon"
    return hashlib.sha256(session_cookie.encode("utf-8")).hexdigest()[:24]


def _origin_of(url: str) -> str | None:
    try:
        parsed = urlsplit(url.strip())
        port = parsed.port
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme not in ("http", "https") or not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    if port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def generate_token(session_cookie: str | None = None) -> str:
    """Mint a signed, timed CSRF token bound to `session_cookie` (or `'anon'` before login)."""
    return _serializer().dumps({"sub": _subject(session_cookie), "n": secrets.token_hex(8)})


def token_for_request(request: Request) -> str:
    """Mint a signed CSRF token bound to the caller's current request session cookie."""
    return generate_token(request.cookies.get(_SESSION_COOKIE))


def verify_token(token: str | None, *, session_cookie: str | None = None) -> bool:
    """Verify a signed CSRF token is unexpired and bound to the caller's session subject."""
    if not token or not isinstance(token, str):
        return False
    try:
        data = _serializer().loads(token, max_age=CSRF_MAX_AGE)
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return False
    if not isinstance(data, dict) or not isinstance(data.get("sub"), str):
        return False
    return hmac.compare_digest(data["sub"], _subject(session_cookie))


def verify_origin(request: Request) -> bool:
    """Check Origin or Referer header against `public_url` and request host when present."""
    allowed: set[str] = set()
    pub = _origin_of(get_settings().public_url)
    if pub:
        allowed.add(pub)
    req_origin = _origin_of(str(request.url))
    if req_origin:
        allowed.add(req_origin)
    host = request.headers.get("host", "").strip()
    if host:
        host_origin = _origin_of(f"{request.url.scheme}://{host}")
        if host_origin:
            allowed.add(host_origin)

    origin = request.headers.get("origin")
    if origin is not None:
        if origin.strip().lower() == "null":
            return False
        norm = _origin_of(origin)
        return norm is not None and norm in allowed

    referer = request.headers.get("referer")
    if referer is not None:
        norm = _origin_of(referer)
        return norm is not None and norm in allowed

    return True


def verify_request(request: Request, token: str | None = None) -> bool:
    """Return True iff Origin/Referer and signed CSRF token (form or header) are valid."""
    if not verify_origin(request):
        return False
    candidate = token or request.headers.get(CSRF_HEADER)
    return verify_token(candidate, session_cookie=request.cookies.get(_SESSION_COOKIE))


def require_csrf(request: Request, token: str | None = None) -> None:
    """Enforce Origin/Referer and signed CSRF token on form mutations; raise 403 on failure."""
    if not verify_origin(request):
        raise forbidden("Cross-origin form submission rejected", code="invalid_origin")
    candidate = token or request.headers.get(CSRF_HEADER)
    if not verify_token(candidate, session_cookie=request.cookies.get(_SESSION_COOKIE)):
        raise forbidden("Missing or invalid CSRF token", code="invalid_csrf")
