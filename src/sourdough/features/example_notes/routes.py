"""FastAPI HTML + JSON routes for the starter `example_notes` reference slice."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, Field

from sourdough.core import actions, auth, csrf, db, roles, workspaces
from sourdough.core.actor import Actor
from sourdough.core.config import get_settings
from sourdough.core.errors import ApiError, forbidden, human_only, unauthorized
from sourdough.features.example_notes import service

router = APIRouter(tags=["example_notes"])

_FLASH_COOKIE = "sourdough_flash"
_FLASH_MAX_AGE = 120


def _flash_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="sourdough-flash-v1")


def _redirect_with_flash(url: str, message: str) -> RedirectResponse:
    resp = RedirectResponse(url, status_code=303)
    signed = _flash_serializer().dumps({"m": message[:500]})
    resp.set_cookie(
        _FLASH_COOKIE,
        signed,
        max_age=_FLASH_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=get_settings().cookie_secure,
        path="/",
    )
    return resp


def _pop_flash(request: Request) -> tuple[str | None, bool]:
    raw = request.cookies.get(_FLASH_COOKIE)
    if not raw:
        return (None, False)
    try:
        data = _flash_serializer().loads(raw, max_age=_FLASH_MAX_AGE)
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return (None, True)
    msg = data.get("m") if isinstance(data, dict) else None
    return (msg if isinstance(msg, str) and msg else None, True)


def _human_for_html(request: Request) -> Actor | None:
    return auth.authenticate_cookie(request.cookies.get(auth.SESSION_COOKIE))


def _require_human_for_form(request: Request) -> Actor | None:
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


def _require_api_actor(
    request: Request, tool_name: str, *, alt_tool_name: str | None = None
) -> Actor:
    actor = auth.actor_from_headers_and_cookies(
        authorization=request.headers.get("authorization"),
        session_cookie=request.cookies.get(auth.SESSION_COOKIE),
    )
    if actor is None:
        raise unauthorized("Sign in or pass a valid Bearer token")
    if actor.kind == "agent":
        allowed = roles.tool_allowed(actor.agent_role_slug, tool_name) or (
            alt_tool_name is not None and roles.tool_allowed(actor.agent_role_slug, alt_tool_name)
        )
        if not allowed:
            raise forbidden(f"Role '{actor.agent_role_slug}' may not call '{tool_name}'")
    return actor


class NoteCreateBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = ""
    tags: list[str] = Field(default_factory=list)
    pinned: bool = False


class NoteUpdateBody(BaseModel):
    title: str | None = None
    body: str | None = None
    tags: list[str] | None = None
    pinned: bool | None = None


class DispatchBody(BaseModel):
    recipient: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=4000)
    require_review: bool = False


@router.get("/notes", response_class=HTMLResponse, include_in_schema=False)
def notes_page(request: Request) -> Response:
    actor = _human_for_html(request)
    if actor is None:
        return RedirectResponse("/login?next=/notes", status_code=303)
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = workspaces.get_workspace_state(conn, actor.workspace_id)
        pending_count = len(actions.list_actions(conn, status="pending", limit=200))
    notes = service.list_notes(actor)
    dispatches = service.list_dispatches(actor)
    flash_msg, should_clear = _pop_flash(request)
    resp = request.app.state.templates.TemplateResponse(
        request,
        "notes.html",
        {
            "actor": actor,
            "workspace": ws,
            "pending_count": pending_count,
            "notes": notes,
            "dispatches": dispatches,
            "flash": flash_msg,
            "csrf_token": csrf.token_for_request(request),
            "active_nav": "notes",
        },
    )
    if should_clear:
        resp.delete_cookie(_FLASH_COOKIE, path="/")
    return resp


@router.post("/notes", include_in_schema=False)
def notes_create_form(
    request: Request,
    title: str = Form(...),
    body: str = Form(""),
    tags: str = Form(""),
    csrf_token: str = Form(""),
) -> Response:
    actor = _require_human_for_form(request)
    if actor is None:
        return RedirectResponse("/login?next=/notes", status_code=303)
    csrf.require_csrf(request, csrf_token)
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    service.create_note(actor, title=title, body=body, tags=tag_list)
    return _redirect_with_flash("/notes", "Note saved")


@router.post("/notes/{note_id}/dispatch", include_in_schema=False)
def notes_dispatch_form(
    request: Request,
    note_id: UUID,
    recipient: str = Form(...),
    summary: str = Form(...),
    csrf_token: str = Form(""),
) -> Response:
    actor = _require_human_for_form(request)
    if actor is None:
        return RedirectResponse("/login?next=/notes", status_code=303)
    csrf.require_csrf(request, csrf_token)
    try:
        action = service.propose_dispatch(
            actor, note_id=note_id, recipient=recipient, summary=summary
        )
    except ApiError as exc:
        return _redirect_with_flash("/notes", exc.message)
    if action["status"] == "completed":
        return _redirect_with_flash("/notes", "Dispatched immediately (auto)")
    return _redirect_with_flash("/queue", "Action queued for review")


@router.post("/notes/{note_id}/delete", include_in_schema=False)
def notes_delete_form(
    request: Request, note_id: UUID, csrf_token: str = Form("")
) -> Response:
    actor = _require_human_for_form(request)
    if actor is None:
        return RedirectResponse("/login?next=/notes", status_code=303)
    csrf.require_csrf(request, csrf_token)
    service.delete_note(actor, note_id)
    return _redirect_with_flash("/notes", "Note deleted")


@router.get("/api/notes")
def api_list_notes(request: Request) -> dict[str, Any]:
    actor = _require_api_actor(request, "note_list")
    return {"notes": service.list_notes(actor), "dispatches": service.list_dispatches(actor)}


@router.post("/api/notes", status_code=201)
def api_create_note(request: Request, body: NoteCreateBody) -> dict[str, Any]:
    actor = _require_api_actor(request, "note_create")
    return {
        "note": service.create_note(
            actor, title=body.title, body=body.body, tags=body.tags, pinned=body.pinned
        )
    }


@router.patch("/api/notes/{note_id}")
def api_update_note(request: Request, note_id: UUID, body: NoteUpdateBody) -> dict[str, Any]:
    actor = _require_api_actor(request, "note_update")
    return {
        "note": service.update_note(
            actor, note_id, title=body.title, body=body.body, tags=body.tags, pinned=body.pinned
        )
    }


@router.delete("/api/notes/{note_id}", status_code=204)
def api_delete_note(request: Request, note_id: UUID) -> Response:
    actor = _require_api_actor(request, "note_delete", alt_tool_name="note_update")
    service.delete_note(actor, note_id)
    return Response(status_code=204)


@router.post("/api/notes/{note_id}/dispatch", status_code=201)
def api_propose_dispatch(request: Request, note_id: UUID, body: DispatchBody) -> dict[str, Any]:
    actor = _require_api_actor(request, "note_propose_dispatch")
    action = service.propose_dispatch(
        actor,
        note_id=note_id,
        recipient=body.recipient,
        summary=body.summary,
        require_review=body.require_review,
    )
    return {"action": action}
