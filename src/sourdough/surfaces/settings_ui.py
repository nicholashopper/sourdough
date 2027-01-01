"""Workspace settings UI (authority dial, decision provider, invites, agents) and KB UI."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from sourdough.core import actions, auth, csrf, db, kb, roles, workspaces
from sourdough.core.actor import Actor
from sourdough.core.config import get_settings
from sourdough.core.errors import ApiError
from sourdough.surfaces import auth_ui

router = APIRouter(tags=["settings_kb"], include_in_schema=False)


def _render_settings(
    request: Request,
    actor: Actor,
    *,
    flash: str | None = None,
    minted_token: str | None = None,
    minted_agent: str | None = None,
    invite_url: str | None = None,
) -> Response:
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = workspaces.get_workspace_state(conn, actor.workspace_id)
        pending_count = len(actions.list_actions(conn, status="pending", limit=200))
        members = workspaces.list_members(conn)
        agents = workspaces.list_agents(conn)
    return request.app.state.templates.TemplateResponse(
        request,
        "settings.html",
        {
            "actor": actor,
            "workspace": ws,
            "pending_count": pending_count,
            "members": members,
            "agents": agents,
            "defined_roles": roles.list_roles(),
            "public_url": get_settings().public_url,
            "flash": flash,
            "minted_token": minted_token,
            "minted_agent": minted_agent,
            "invite_url": invite_url,
            "csrf_token": csrf.token_for_request(request),
            "active_nav": "settings",
        },
    )


@router.get("/kb", response_class=HTMLResponse)
def kb_page(request: Request, q: str = "") -> Response:
    actor = auth_ui.human_actor_for_html(request)
    if actor is None:
        return auth_ui.login_redirect("/kb")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = workspaces.get_workspace_state(conn, actor.workspace_id)
        pending_count = len(actions.list_actions(conn, status="pending", limit=200))
        items = kb.search_items(conn, q, limit=50)
    flash_msg, should_clear = auth_ui.pop_flash(request)
    resp = request.app.state.templates.TemplateResponse(
        request,
        "kb.html",
        {
            "actor": actor,
            "workspace": ws,
            "pending_count": pending_count,
            "items": items,
            "query": q,
            "flash": flash_msg,
            "csrf_token": csrf.token_for_request(request),
            "active_nav": "kb",
        },
    )
    return auth_ui.clear_flash_cookie(resp, should_clear)


@router.post("/kb")
def kb_create_form(
    request: Request,
    title: str = Form(...),
    body: str = Form(...),
    kind: str = Form("fact"),
    visibility: Literal["workspace", "private"] = Form("workspace"),
    csrf_token: str = Form(""),
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/kb")
    csrf.require_csrf(request, csrf_token)
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        kb.create_item(conn, actor, title=title, body=body, kind=kind, visibility=visibility)
    return auth_ui.redirect_with_flash("/kb", "Saved to knowledge base")


@router.post("/kb/{item_id}/confirm")
def kb_confirm_form(
    request: Request, item_id: UUID, csrf_token: str = Form("")
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/kb")
    csrf.require_csrf(request, csrf_token)
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        kb.confirm_item(conn, actor, item_id)
    return auth_ui.redirect_with_flash("/kb", "Item confirmed")


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request) -> Response:
    actor = auth_ui.human_actor_for_html(request)
    if actor is None:
        return auth_ui.login_redirect("/settings")
    flash_msg, should_clear = auth_ui.pop_flash(request)
    resp = _render_settings(request, actor, flash=flash_msg)
    return auth_ui.clear_flash_cookie(resp, should_clear)


@router.post("/settings/authority")
def settings_authority_form(
    request: Request,
    default_authority_mode: workspaces.AuthorityMode = Form(...),
    decision_provider: str = Form("none"),
    review_everything: str | None = Form(None),
    csrf_token: str = Form(""),
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/settings")
    csrf.require_csrf(request, csrf_token)
    try:
        workspaces.update_workspace_authority(
            actor,
            default_authority_mode=default_authority_mode,
            review_everything=review_everything == "on",
            decision_provider=decision_provider,
        )
    except ApiError as exc:
        return auth_ui.redirect_with_flash("/settings", exc.message)
    return auth_ui.redirect_with_flash("/settings", "Workspace policy updated")


@router.post("/settings/agents", response_class=HTMLResponse)
def settings_mint_agent(
    request: Request,
    agent_name: str = Form(...),
    role_slug: str = Form(""),
    csrf_token: str = Form(""),
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/settings")
    csrf.require_csrf(request, csrf_token)
    try:
        minted = auth.create_agent_and_token(
            actor, agent_name=agent_name, role_slug=role_slug.strip() or None
        )
    except ApiError as exc:
        return auth_ui.redirect_with_flash("/settings", exc.message)
    return _render_settings(
        request,
        actor,
        flash="Agent token minted (shown once below)",
        minted_token=minted["token"],
        minted_agent=minted["agent"]["name"],
    )


@router.post("/settings/agents/{agent_id}/revoke")
def settings_revoke_agent(
    request: Request, agent_id: UUID, csrf_token: str = Form("")
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/settings")
    csrf.require_csrf(request, csrf_token)
    auth.revoke_agent(actor, agent_id)
    return auth_ui.redirect_with_flash("/settings", "Agent revoked")


@router.post("/settings/invites", response_class=HTMLResponse)
def settings_create_invite(
    request: Request,
    role: Literal["admin", "member", "guest"] = Form("member"),
    csrf_token: str = Form(""),
) -> Response:
    actor = auth_ui.require_human_for_form(request)
    if actor is None:
        return auth_ui.login_redirect("/settings")
    csrf.require_csrf(request, csrf_token)
    try:
        inv = auth.create_invite(actor, role=role)
    except ApiError as exc:
        return auth_ui.redirect_with_flash("/settings", exc.message)
    url = f"{get_settings().public_url}/join/{inv['token']}"
    return _render_settings(
        request,
        actor,
        flash="One-time invite created (shown once below)",
        invite_url=url,
    )
