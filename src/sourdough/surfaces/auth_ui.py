"""Web authentication, signed flash cookies, workspace bootstrap, and invite redemption routes."""

from __future__ import annotations

from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from sourdough.core import auth, csrf
from sourdough.core.actor import Actor
from sourdough.core.config import get_settings
from sourdough.core.errors import ApiError, forbidden, human_only

router = APIRouter(tags=["auth_ui"], include_in_schema=False)

FLASH_COOKIE = "sourdough_flash"
FLASH_MAX_AGE = 120


def _flash_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="sourdough-flash-v1")


def home_path_for(request: Request) -> str:
    """Return the mounted workspace home path (`/notes` or `/queue` after ejection)."""
    state = getattr(getattr(request, "app", None), "state", None)
    path = getattr(state, "home_path", None) if state is not None else None
    return str(path) if isinstance(path, str) and path.startswith("/") else "/queue"


def safe_next(next_url: str | None, *, default: str = "/queue") -> str:
    """Allow only same-origin relative redirect targets (never protocol-relative or external URLs)."""
    if (
        next_url
        and next_url.startswith("/")
        and not next_url.startswith("//")
        and not next_url.startswith("/\\")
        and "\r" not in next_url
        and "\n" not in next_url
    ):
        return next_url
    return default


def set_flash(response: Response, message: str) -> Response:
    """Attach a signed, one-time HttpOnly flash cookie to a response."""
    signed = _flash_serializer().dumps({"m": message[:500]})
    response.set_cookie(
        FLASH_COOKIE,
        signed,
        max_age=FLASH_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=get_settings().cookie_secure,
        path="/",
    )
    return response


def redirect_with_flash(url: str, message: str, *, status_code: int = 303) -> RedirectResponse:
    """Return a 303 redirect carrying a signed one-time HttpOnly flash banner."""
    resp = RedirectResponse(url, status_code=status_code)
    set_flash(resp, message)
    return resp


def pop_flash(request: Request) -> tuple[str | None, bool]:
    """Read and verify any pending signed flash cookie; returns `(message, should_clear)`."""
    raw = request.cookies.get(FLASH_COOKIE)
    if not raw:
        return (None, False)
    try:
        data = _flash_serializer().loads(raw, max_age=FLASH_MAX_AGE)
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return (None, True)
    msg = data.get("m") if isinstance(data, dict) else None
    return (msg if isinstance(msg, str) and msg else None, True)


def clear_flash_cookie(response: Response, should_clear: bool) -> Response:
    if should_clear:
        response.delete_cookie(FLASH_COOKIE, path="/")
    return response


def human_actor_for_html(request: Request) -> Actor | None:
    """Authenticate an HTML page strictly via human session cookie (never Bearer tokens)."""
    return auth.authenticate_cookie(request.cookies.get(auth.SESSION_COOKIE))


def require_human_for_form(request: Request) -> Actor | None:
    """Require a signed-in human browser session for HTML form POSTs; reject Bearer tokens with 403."""
    if request.headers.get("authorization"):
        raise human_only(
            "HTML form endpoints require a signed-in human browser session, not a Bearer token"
        )
    actor = auth.authenticate_cookie(request.cookies.get(auth.SESSION_COOKIE))
    if actor is None:
        return None
    if not actor.is_human:
        raise human_only("Only a signed-in human member can submit HTML forms")
    return actor


def login_redirect(next_path: str) -> RedirectResponse:
    return RedirectResponse(f"/login?next={quote(next_path, safe='/?=&')}", status_code=303)


def _set_session_cookie(response: Response, *, workspace_id: UUID, user_id: UUID) -> None:
    s = get_settings()
    token = auth.sign_session(workspace_id, user_id)
    response.set_cookie(
        auth.SESSION_COOKIE,
        token,
        max_age=auth.SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=s.cookie_secure,
        path="/",
    )


def _render_login(
    request: Request,
    *,
    next_url: str,
    error: str | None = None,
    flash: str | None = None,
    status_code: int = 200,
) -> Response:
    s = get_settings()
    return request.app.state.templates.TemplateResponse(
        request,
        "login.html",
        {
            "next": next_url,
            "error": error,
            "flash": flash,
            "demo_mode": s.demo_mode,
            "allow_signup": s.allow_signup,
            "csrf_token": csrf.token_for_request(request),
        },
        status_code=status_code,
    )


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str | None = None) -> Response:
    safe = safe_next(next, default=home_path_for(request))
    flash_msg, should_clear = pop_flash(request)
    resp = _render_login(request, next_url=safe, flash=flash_msg)
    return clear_flash_cookie(resp, should_clear)


@router.post("/login")
def login_submit(
    request: Request,
    slug: str = Form(...),
    identity: str = Form(...),
    passcode: str = Form(...),
    next: str = Form(""),
    csrf_token: str = Form(""),
) -> Response:
    csrf.require_csrf(request, csrf_token)
    auth.enforce_auth_rate_limit(
        "login", f"{auth.client_ip_from_request(request)}:{slug.strip().lower()}"
    )
    safe = safe_next(next, default=home_path_for(request))
    try:
        actor = auth.authenticate_passcode(slug, identity, passcode)
    except ApiError as exc:
        return _render_login(request, next_url=safe, error=exc.message, status_code=401)
    assert actor.user_id is not None
    resp = RedirectResponse(safe, status_code=303)
    _set_session_cookie(resp, workspace_id=actor.workspace_id, user_id=actor.user_id)
    return resp


@router.post("/bootstrap")
def bootstrap_workspace(
    request: Request,
    slug: str = Form(...),
    name: str = Form(...),
    owner_name: str = Form(...),
    passcode: str = Form(...),
    csrf_token: str = Form(""),
) -> Response:
    if not get_settings().allow_signup:
        raise forbidden("Workspace signup is disabled", code="signup_disabled")
    csrf.require_csrf(request, csrf_token)
    auth.enforce_auth_rate_limit("bootstrap", auth.client_ip_from_request(request))
    home = home_path_for(request)
    try:
        created = auth.create_workspace_with_owner(
            slug=slug, name=name, owner_name=owner_name, passcode=passcode
        )
    except ApiError as exc:
        return _render_login(
            request, next_url=home, error=exc.message, status_code=exc.status_code
        )
    resp = redirect_with_flash(home, "Workspace created")
    _set_session_cookie(
        resp, workspace_id=created["workspace"]["id"], user_id=created["user"]["id"]
    )
    return resp


@router.get("/join/{token}", response_class=HTMLResponse)
def join_page(request: Request, token: str) -> Response:
    flash_msg, should_clear = pop_flash(request)
    resp = request.app.state.templates.TemplateResponse(
        request,
        "join.html",
        {
            "token": token,
            "error": None,
            "flash": flash_msg,
            "csrf_token": csrf.token_for_request(request),
        },
    )
    return clear_flash_cookie(resp, should_clear)


@router.post("/join/{token}")
def join_submit(
    request: Request,
    token: str,
    display_name: str = Form(...),
    passcode: str = Form(...),
    email: str = Form(""),
    csrf_token: str = Form(""),
) -> Response:
    csrf.require_csrf(request, csrf_token)
    auth.enforce_auth_rate_limit("join", auth.client_ip_from_request(request))
    try:
        actor = auth.redeem_invite(
            token=token,
            display_name=display_name,
            passcode=passcode,
            email=email or None,
        )
    except ApiError as exc:
        return request.app.state.templates.TemplateResponse(
            request,
            "join.html",
            {
                "token": token,
                "error": exc.message,
                "csrf_token": csrf.token_for_request(request),
            },
            status_code=exc.status_code,
        )
    assert actor.user_id is not None
    resp = redirect_with_flash(home_path_for(request), "Joined workspace")
    _set_session_cookie(resp, workspace_id=actor.workspace_id, user_id=actor.user_id)
    return resp


@router.post("/logout")
def logout(request: Request, csrf_token: str = Form("")) -> Response:
    if request.headers.get("authorization"):
        raise human_only("HTML form endpoints require a human browser session")
    if request.cookies.get(auth.SESSION_COOKIE):
        csrf.require_csrf(request, csrf_token)
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.SESSION_COOKIE, path="/")
    return resp
