"""Built-in OAuth 2.1 Authorization Server for MCP clients (PKCE S256 + CIMD + DCR)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode
from uuid import UUID

import psycopg
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from jinja2 import TemplateNotFound

from sourdough.core import audit, auth, cimd, csrf, db, roles, workspaces
from sourdough.core.actor import Actor
from sourdough.core.config import get_settings

router = APIRouter(tags=["oauth"], include_in_schema=False)
CODE_TTL_SECONDS = 300
ACCESS_TOKEN_TTL_SECONDS = 3600
REFRESH_TOKEN_TTL_DAYS = 30


def _err(code: str, desc: str | None = None, status: int = 400) -> JSONResponse:
    body = {"error": code} if desc is None else {"error": code, "error_description": desc}
    return JSONResponse(body, status_code=status)


def _issuer() -> str:
    return get_settings().public_url


def _ticket_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="sourdough-oauth-ticket-v1")


def _verify_pkce_s256(verifier: str, expected_challenge: str) -> bool:
    if not (43 <= len(verifier) <= 128):
        return False
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    actual = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(actual, expected_challenge)


def _lookup_client(client_id: str) -> cimd.ClientMetadata | None:
    if cimd.is_metadata_url(client_id):
        meta = cimd.fetch(client_id)
        with db.system_tx() as conn:
            conn.execute(
                """INSERT INTO oauth_client (client_id, client_name, redirect_uris, source)
                   VALUES (%s, %s, %s, 'cimd')
                   ON CONFLICT (client_id) DO UPDATE
                     SET client_name = EXCLUDED.client_name, redirect_uris = EXCLUDED.redirect_uris""",
                (meta.client_id, meta.client_name, list(meta.redirect_uris)),
            )
        return meta
    with db.system_tx() as conn:
        row = conn.execute(
            "SELECT client_id, client_name, redirect_uris, source FROM oauth_client WHERE client_id = %s",
            (client_id,),
        ).fetchone()
    if row is None:
        return None
    return cimd.ClientMetadata(
        client_id=row["client_id"], client_name=row["client_name"],
        redirect_uris=tuple(row["redirect_uris"]), kind=row["source"],
    )


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource_metadata() -> dict[str, Any]:
    iss = _issuer()
    return {
        "resource": f"{iss}/mcp",
        "authorization_servers": [iss],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["mcp"],
    }


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/mcp")
def authorization_server_metadata() -> dict[str, Any]:
    iss = _issuer()
    return {
        "issuer": iss,
        "authorization_endpoint": f"{iss}/oauth/authorize",
        "token_endpoint": f"{iss}/oauth/token",
        "registration_endpoint": f"{iss}/oauth/register",
        "revocation_endpoint": f"{iss}/oauth/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "client_id_metadata_document_supported": True,
        "scopes_supported": ["mcp"],
    }


@router.post("/oauth/register")
async def register_client(request: Request) -> JSONResponse:
    allowed, retry = auth.check_auth_rate_limit(
        "oauth_register", auth.client_ip_from_request(request)
    )
    if not allowed:
        return JSONResponse({"error": "rate_limited"}, status_code=429, headers={"Retry-After": str(retry)})
    try:
        body = await request.json()
    except ValueError:
        return _err("invalid_client_metadata")
    if not isinstance(body, dict):
        return _err("invalid_client_metadata")
    uris = body.get("redirect_uris")
    if (
        not isinstance(uris, list)
        or not uris
        or len(uris) > cimd.MAX_REDIRECT_URIS
        or not all(cimd.redirect_uri_ok(u) for u in uris)
    ):
        return _err("invalid_redirect_uri")
    client_name = str(body.get("client_name") or "MCP Client").strip()[: cimd.NAME_MAX] or "MCP Client"
    client_id = f"sdc_{secrets.token_urlsafe(18)}"
    with db.system_tx() as conn:
        conn.execute(
            "INSERT INTO oauth_client (client_id, client_name, redirect_uris, source) VALUES (%s, %s, %s, 'dcr')",
            (client_id, client_name, uris),
        )
    return JSONResponse(
        {
            "client_id": client_id, "client_name": client_name, "redirect_uris": uris,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        },
        status_code=201,
    )


def _render_consent(
    *,
    request: Request,
    actor: Actor,
    workspace: dict[str, Any],
    client: cimd.ClientMetadata,
    ticket: str,
    available_roles: tuple[roles.RoleSpec, ...],
    csrf_token: str,
) -> Response:
    state = getattr(getattr(request, "app", None), "state", None)
    templates = getattr(state, "templates", None) if state is not None else None
    if templates is not None:
        try:
            ctx = {
                "actor": actor, "workspace": workspace, "client": client,
                "ticket": ticket, "available_roles": available_roles, "csrf_token": csrf_token,
            }
            return templates.TemplateResponse(request, "oauth_consent.html", ctx)
        except TemplateNotFound:
            pass
    opts = "".join(
        f'<option value="{html.escape(r.slug)}">{html.escape(r.label)} ({html.escape(r.slug)})</option>'
        for r in available_roles
    )
    role_block = f'<label>Agent role <select name="role_slug">{opts}</select></label>' if opts else ""
    ws_name = html.escape(str(workspace.get("name") or workspace.get("slug") or ""))
    return HTMLResponse(
        f'<!doctype html><html><head><meta charset="utf-8"><title>Connect Agent</title></head><body>'
        f"<h2>Connect {html.escape(client.client_name)}</h2>"
        f"<p>Workspace: <strong>{ws_name}</strong> ({html.escape(actor.name)})</p>"
        f'<form method="post" action="/oauth/authorize">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token)}">'
        f'<input type="hidden" name="ticket" value="{html.escape(ticket)}">'
        f'<label>Agent label <input name="agent_name" value="{html.escape(client.client_name)}" required></label>'
        f'{role_block}<button type="submit" name="decision" value="approve">Approve</button>'
        f'<button type="submit" name="decision" value="deny">Deny</button></form></body></html>'
    )


@router.get("/oauth/authorize", response_model=None)
def authorize_get(
    request: Request,
    client_id: str = "",
    redirect_uri: str = "",
    response_type: str = "",
    code_challenge: str = "",
    code_challenge_method: str = "",
    state: str = "",
) -> Response:
    actor = auth.authenticate_cookie(request.cookies.get(auth.SESSION_COOKIE))
    if actor is None:
        next_url = quote(
            str(request.url.path) + (f"?{request.url.query}" if request.url.query else ""), safe=""
        )
        return RedirectResponse(f"/login?next={next_url}", status_code=302)
    if not actor.can_manage_agents:
        return _err("access_denied", "Workspace guests cannot connect agents", 403)
    if response_type != "code" or code_challenge_method != "S256" or not code_challenge:
        return _err("invalid_request")
    try:
        client = _lookup_client(client_id)
    except cimd.CimdError as exc:
        return _err("invalid_client", str(exc))
    if client is None or not cimd.match_redirect(redirect_uri, client.redirect_uris):
        return _err("invalid_redirect_uri")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = workspaces.get_workspace_state(conn, actor.workspace_id)
    ticket = _ticket_serializer().dumps({
        "ws": str(actor.workspace_id), "uid": str(actor.user_id), "client_id": client.client_id,
        "redirect_uri": redirect_uri, "code_challenge": code_challenge, "state": state,
    })
    return _render_consent(
        request=request, actor=actor, workspace=ws, client=client,
        ticket=ticket, available_roles=roles.list_roles(), csrf_token=csrf.token_for_request(request),
    )


def _resolve_oauth_agent(
    conn: db.Conn, actor: Actor, *, name: str, role_slug: str | None, client_id: str, rotate: bool
) -> tuple[UUID | None, JSONResponse | None]:
    existing = conn.execute(
        "SELECT id, owner_user_id, role_slug, client_id, revoked_at FROM agent_identity WHERE name = %s FOR UPDATE",
        (name,),
    ).fetchone()
    if existing is not None:
        if existing["revoked_at"] is not None:
            return (None, _err("agent_revoked", "Agent name was revoked and cannot be reused", 409))
        can_rotate = (
            rotate
            and (actor.is_admin or existing["owner_user_id"] == actor.user_id)
            and existing["role_slug"] == role_slug
            and existing["client_id"] == client_id
        )
        if not can_rotate:
            return (None, _err("agent_name_taken", f"Agent '{name}' already exists", 409))
        return (existing["id"], None)
    try:
        inserted = conn.execute(
            "INSERT INTO agent_identity (workspace_id, owner_user_id, name, role_slug, client_id) VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (actor.workspace_id, actor.user_id, name, role_slug, client_id),
        ).fetchone()
    except psycopg.errors.UniqueViolation:
        return (None, _err("agent_name_taken", f"Agent '{name}' already exists", 409))
    assert inserted is not None
    return (inserted["id"], None)


@router.post("/oauth/authorize", response_model=None)
def authorize_post(
    request: Request,
    ticket: str = Form(...),
    decision: str = Form(...),
    agent_name: str = Form("BYO Agent"),
    role_slug: str = Form(""),
    csrf_token: str = Form(""),
    rotate: bool = Form(False),
) -> RedirectResponse | JSONResponse:
    if not csrf.verify_request(request, csrf_token):
        return _err("invalid_csrf", "Missing or invalid CSRF token", 403)
    actor = auth.authenticate_cookie(request.cookies.get(auth.SESSION_COOKIE))
    if actor is None or actor.user_id is None:
        return _err("access_denied", status=401)
    if not actor.can_manage_agents:
        return _err("access_denied", "Workspace guests cannot connect agents", 403)
    try:
        data = _ticket_serializer().loads(ticket, max_age=600)
    except (BadSignature, SignatureExpired):
        return _err("invalid_request", "Expired consent ticket")
    if data["ws"] != str(actor.workspace_id) or data["uid"] != str(actor.user_id):
        return _err("access_denied", status=403)

    redirect_uri = str(data["redirect_uri"])
    state = str(data.get("state") or "")
    sep = "&" if "?" in redirect_uri else "?"
    if decision != "approve":
        params = {"error": "access_denied", **({"state": state} if state else {})}
        return RedirectResponse(f"{redirect_uri}{sep}{urlencode(params)}", status_code=302)

    chosen_role = role_slug.strip() or None
    if roles.list_roles() and chosen_role is None and not actor.is_admin:
        return _err("invalid_scope", "A role is required", 403)
    if chosen_role is not None and roles.get_role(chosen_role) is None:
        return _err("invalid_scope", "Unknown role")

    raw_code = f"sdc_{secrets.token_urlsafe(32)}"
    expires_at = datetime.now(UTC) + timedelta(seconds=CODE_TTL_SECONDS)
    clean_name = agent_name.strip()[:80] or "BYO Agent"

    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        agent_id, err_resp = _resolve_oauth_agent(
            conn, actor, name=clean_name, role_slug=chosen_role, client_id=data["client_id"], rotate=rotate
        )
        if err_resp is not None or agent_id is None:
            return err_resp or _err("server_error", status=500)
        grant = conn.execute(
            "INSERT INTO oauth_grant (workspace_id, user_id, agent_id, client_id) VALUES (%s, %s, %s, %s) RETURNING id",
            (actor.workspace_id, actor.user_id, agent_id, data["client_id"]),
        ).fetchone()
        assert grant is not None
        audit.record(
            conn, actor, authority="human", event_type="oauth.grant_approved",
            target_table="oauth_grant", target_id=grant["id"],
            payload={"client_id": data["client_id"], "agent_name": clean_name, "role_slug": chosen_role},
        )
    with db.system_tx() as conn:
        conn.execute(
            "INSERT INTO oauth_code (code_hash, workspace_id, grant_id, redirect_uri, code_challenge, expires_at) VALUES (%s, %s, %s, %s, %s, %s)",
            (auth.hash_secret(raw_code), actor.workspace_id, grant["id"], redirect_uri, data["code_challenge"], expires_at),
        )
    params = {"code": raw_code, **({"state": state} if state else {})}
    return RedirectResponse(f"{redirect_uri}{sep}{urlencode(params)}", status_code=302)


def _issue_tokens(
    conn: db.Conn, workspace_id: UUID, user_id: UUID, agent_id: UUID, grant_id: UUID
) -> dict[str, Any]:
    access_raw = f"sda_{secrets.token_urlsafe(32)}"
    refresh_raw = f"sdr_{secrets.token_urlsafe(32)}"
    now = datetime.now(UTC)
    conn.execute(
        "INSERT INTO api_token (token_hash, workspace_id, user_id, agent_id, grant_id, expires_at) VALUES (%s, %s, %s, %s, %s, %s)",
        (auth.hash_secret(access_raw), workspace_id, user_id, agent_id, grant_id, now + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS)),
    )
    conn.execute(
        "INSERT INTO oauth_refresh_token (token_hash, workspace_id, grant_id, expires_at) VALUES (%s, %s, %s, %s)",
        (auth.hash_secret(refresh_raw), workspace_id, grant_id, now + timedelta(days=REFRESH_TOKEN_TTL_DAYS)),
    )
    return {
        "access_token": access_raw, "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS, "refresh_token": refresh_raw, "scope": "mcp",
    }


@router.post("/oauth/token")
def token_endpoint(
    grant_type: str = Form(...),
    code: str = Form(""),
    redirect_uri: str = Form(""),
    code_verifier: str = Form(""),
    client_id: str = Form(""),
    refresh_token: str = Form(""),
) -> JSONResponse:
    now = datetime.now(UTC)
    if grant_type == "authorization_code":
        if not code or not client_id:
            return _err("invalid_grant")
        with db.system_tx() as conn:
            row = conn.execute(
                """SELECT c.code_hash, c.workspace_id, c.grant_id, c.redirect_uri,
                          c.code_challenge, c.expires_at, c.consumed_at,
                          g.user_id, g.agent_id, g.client_id, g.revoked_at
                   FROM oauth_code c
                   JOIN oauth_grant g ON g.workspace_id = c.workspace_id AND g.id = c.grant_id
                   WHERE c.code_hash = %s FOR UPDATE""",
                (auth.hash_secret(code),),
            ).fetchone()
            if (
                row is None or row["consumed_at"] is not None or row["revoked_at"] is not None
                or row["expires_at"] <= now or row["redirect_uri"] != redirect_uri
                or row["client_id"] != client_id or not _verify_pkce_s256(code_verifier, row["code_challenge"])
            ):
                return _err("invalid_grant")
            conn.execute("UPDATE oauth_code SET consumed_at = now() WHERE code_hash = %s", (row["code_hash"],))
            return JSONResponse(_issue_tokens(conn, row["workspace_id"], row["user_id"], row["agent_id"], row["grant_id"]))

    if grant_type == "refresh_token":
        with db.system_tx() as conn:
            row = conn.execute(
                """SELECT r.token_hash, r.workspace_id, r.grant_id, r.expires_at,
                          r.rotated_at, r.revoked_at, g.user_id, g.agent_id,
                          g.client_id, g.revoked_at AS grant_revoked
                   FROM oauth_refresh_token r
                   JOIN oauth_grant g ON g.workspace_id = r.workspace_id AND g.id = r.grant_id
                   WHERE r.token_hash = %s FOR UPDATE""",
                (auth.hash_secret(refresh_token),),
            ).fetchone()
            if (
                row is None or row["revoked_at"] is not None or row["grant_revoked"] is not None
                or row["expires_at"] <= now or (client_id and row["client_id"] != client_id)
            ):
                return _err("invalid_grant")
            if row["rotated_at"] is not None:
                conn.execute("UPDATE oauth_grant SET revoked_at = now() WHERE workspace_id = %s AND id = %s", (row["workspace_id"], row["grant_id"]))
                conn.execute("UPDATE api_token SET revoked_at = now() WHERE workspace_id = %s AND grant_id = %s AND revoked_at IS NULL", (row["workspace_id"], row["grant_id"]))
                return _err("invalid_grant")
            conn.execute("UPDATE oauth_refresh_token SET rotated_at = now() WHERE token_hash = %s", (row["token_hash"],))
            return JSONResponse(_issue_tokens(conn, row["workspace_id"], row["user_id"], row["agent_id"], row["grant_id"]))

    return _err("unsupported_grant_type")


@router.post("/oauth/revoke")
def revoke_endpoint(token: str = Form(...)) -> JSONResponse:
    digest = auth.hash_secret(token)
    with db.system_tx() as conn:
        conn.execute("UPDATE api_token SET revoked_at = now() WHERE token_hash = %s AND revoked_at IS NULL", (digest,))
        ref = conn.execute(
            "UPDATE oauth_refresh_token SET revoked_at = now() WHERE token_hash = %s RETURNING workspace_id, grant_id",
            (digest,),
        ).fetchone()
        if ref is not None:
            conn.execute("UPDATE api_token SET revoked_at = now() WHERE workspace_id = %s AND grant_id = %s AND revoked_at IS NULL", (ref["workspace_id"], ref["grant_id"]))
            conn.execute("UPDATE oauth_grant SET revoked_at = now() WHERE workspace_id = %s AND id = %s AND revoked_at IS NULL", (ref["workspace_id"], ref["grant_id"]))
    return JSONResponse({"revoked": True})
