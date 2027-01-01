"""Optional `/queue` review surface, Pause brake, Undo controls, and JSON action endpoints."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from sourdough.core import actions, auth, csrf, db, roles, workspaces
from sourdough.core.actor import Actor
from sourdough.core.errors import ApiError, forbidden, human_only, unauthorized
from sourdough.surfaces import auth_ui

router = APIRouter(tags=["queue"])


def _api_actor(request: Request) -> Actor:
    actor = auth.actor_from_headers_and_cookies(
        authorization=request.headers.get("authorization"),
        session_cookie=request.cookies.get(auth.SESSION_COOKIE),
    )
    if actor is None:
        raise unauthorized("Sign in or pass a valid Bearer token")
    return actor


class ApproveBody(BaseModel):
    bound_hash: str
    note: str | None = None


class RejectBody(BaseModel):
    note: str | None = None


class ResolveBody(BaseModel):
    resolution: Literal["completed", "failed"]
    note: str = ""


@router.get("/queue", response_class=HTMLResponse, include_in_schema=False)
def queue_page(request: Request) -> Response:
    actor = auth_ui.human_actor_for_html(request)
    if actor is None:
        return auth_ui.login_redirect("/queue")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = workspaces.get_workspace_state(conn, actor.workspace_id)
        all_actions = actions.list_actions(conn, limit=100)
        vote_rows = conn.execute(
            """SELECT action_id, COUNT(*) AS n
               FROM action_approval WHERE decision = 'approve'
               GROUP BY action_id"""
        ).fetchall()
    votes = {r["action_id"]: int(r["n"]) for r in vote_rows}
    for item in all_actions:
        item["approvals_recorded"] = votes.get(item["id"], 0)
    pending = [a for a in all_actions if a["status"] == "pending"]
    approved = [a for a in all_actions if a["status"] == "approved"]
    uncertain = [a for a in all_actions if a["status"] == "uncertain"]
    history = [a for a in all_actions if a["status"] not in ("pending", "approved", "uncertain")][
        :25
    ]
    flash_msg, should_clear = auth_ui.pop_flash(request)
    resp = request.app.state.templates.TemplateResponse(
        request,
        "queue.html",
        {
            "actor": actor,
            "workspace": ws,
            "pending_count": len(pending),
            "pending": pending,
            "approved": approved,
            "uncertain": uncertain,
            "history": history,
            "flash": flash_msg,
            "csrf_token": csrf.token_for_request(request),
            "active_nav": "queue",
        },
    )
    return auth_ui.clear_flash_cookie(resp, should_clear)


@router.post("/queue/{action_id}/approve", include_in_schema=False)
def queue_approve_form(
    request: Request,
    action_id: UUID,
    bound_hash: str = Form(...),
    note: str = Form(""),
    csrf_token: str = Form(""),
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/queue")
    csrf.require_csrf(request, csrf_token)
    try:
        res = actions.approve_action(actor, action_id, bound_hash=bound_hash, note=note or None)
    except ApiError as exc:
        return auth_ui.redirect_with_flash("/queue", exc.message)
    msg = (
        "Approved (Undo window open)"
        if res["status"] == "approved"
        else "Vote recorded (waiting for quorum)"
    )
    return auth_ui.redirect_with_flash("/queue", msg)


@router.post("/queue/{action_id}/execute", include_in_schema=False)
def queue_execute_form(
    request: Request, action_id: UUID, csrf_token: str = Form("")
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/queue")
    csrf.require_csrf(request, csrf_token)
    try:
        actions.execute_approved_action(actor, action_id, ignore_undo_window=True)
    except ApiError as exc:
        return auth_ui.redirect_with_flash("/queue", exc.message)
    return auth_ui.redirect_with_flash("/queue", "Action executed")


@router.post("/queue/{action_id}/undo", include_in_schema=False)
def queue_undo_form(
    request: Request, action_id: UUID, csrf_token: str = Form("")
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/queue")
    csrf.require_csrf(request, csrf_token)
    try:
        actions.undo_action(actor, action_id)
    except ApiError as exc:
        return auth_ui.redirect_with_flash("/queue", exc.message)
    return auth_ui.redirect_with_flash("/queue", "Action undone")


@router.post("/queue/{action_id}/reject", include_in_schema=False)
def queue_reject_form(
    request: Request,
    action_id: UUID,
    note: str = Form(""),
    csrf_token: str = Form(""),
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/queue")
    csrf.require_csrf(request, csrf_token)
    try:
        actions.reject_action(actor, action_id, note=note or None)
    except ApiError as exc:
        return auth_ui.redirect_with_flash("/queue", exc.message)
    return auth_ui.redirect_with_flash("/queue", "Action rejected")


@router.post("/queue/{action_id}/resolve", include_in_schema=False)
def queue_resolve_form(
    request: Request,
    action_id: UUID,
    resolution: Literal["completed", "failed"] = Form(...),
    csrf_token: str = Form(""),
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/queue")
    csrf.require_csrf(request, csrf_token)
    try:
        actions.resolve_uncertain_action(actor, action_id, resolution=resolution)
    except ApiError as exc:
        return auth_ui.redirect_with_flash("/queue", exc.message)
    return auth_ui.redirect_with_flash("/queue", f"Marked {resolution}")


@router.post("/workspace/pause", include_in_schema=False)
def workspace_pause_toggle(
    request: Request,
    next: str = Form(""),
    csrf_token: str = Form(""),
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return RedirectResponse("/login", status_code=303)
    csrf.require_csrf(request, csrf_token)
    safe = auth_ui.safe_next(next, default=auth_ui.home_path_for(request))
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = workspaces.get_workspace_state(conn, actor.workspace_id)
    target = not bool(ws["paused"])
    try:
        workspaces.set_workspace_paused(actor, paused=target)
    except ApiError as exc:
        return auth_ui.redirect_with_flash(safe, exc.message)
    msg = "Workspace paused" if target else "Workspace resumed"
    return auth_ui.redirect_with_flash(safe, msg)


@router.get("/api/actions")
def api_list_actions(request: Request, status: str | None = None) -> dict[str, Any]:
    actor = _api_actor(request)
    if actor.kind == "agent" and not roles.tool_allowed(actor.agent_role_slug, "action_list"):
        raise forbidden(f"Role '{actor.agent_role_slug}' may not call 'action_list'")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        return {"actions": actions.list_actions(conn, status=status)}


@router.post("/api/actions/{action_id}/approve")
def api_approve_action(request: Request, action_id: UUID, body: ApproveBody) -> dict[str, Any]:
    actor = _api_actor(request)
    return {
        "action": actions.approve_action(
            actor, action_id, bound_hash=body.bound_hash, note=body.note
        )
    }


@router.post("/api/actions/{action_id}/reject")
def api_reject_action(request: Request, action_id: UUID, body: RejectBody) -> dict[str, Any]:
    actor = _api_actor(request)
    return {"action": actions.reject_action(actor, action_id, note=body.note)}


@router.post("/api/actions/{action_id}/undo")
def api_undo_action(request: Request, action_id: UUID) -> dict[str, Any]:
    actor = _api_actor(request)
    return {"action": actions.undo_action(actor, action_id)}


@router.post("/api/actions/{action_id}/execute")
def api_execute_action(
    request: Request, action_id: UUID, ignore_undo_window: bool = False
) -> dict[str, Any]:
    actor = _api_actor(request)
    if ignore_undo_window and not actor.can_approve:
        raise human_only("Only a signed-in human member can skip the Undo window")
    return {
        "action": actions.execute_approved_action(
            actor, action_id, ignore_undo_window=ignore_undo_window
        )
    }


@router.post("/api/actions/{action_id}/resolve")
def api_resolve_action(request: Request, action_id: UUID, body: ResolveBody) -> dict[str, Any]:
    actor = _api_actor(request)
    return {
        "action": actions.resolve_uncertain_action(
            actor, action_id, resolution=body.resolution, note=body.note
        )
    }
