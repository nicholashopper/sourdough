"""Local passcode auth, invites, signed sessions, Bearer tokens, and auth rate limits."""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from sourdough.core import audit, db, roles
from sourdough.core.actor import Actor, MemberRole
from sourdough.core.config import get_settings
from sourdough.core.errors import (
    ApiError,
    bad_request,
    conflict,
    forbidden,
    human_only,
    not_found,
    unauthorized,
)

log = logging.getLogger(__name__)
SESSION_COOKIE = "sourdough_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 14
_PBKDF2_ITERS = 200_000
_LAST_SEEN_THROTTLE_SECONDS = 60


def hash_secret(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_passcode(passcode: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), salt.encode("ascii"), _PBKDF2_ITERS)
    return f"pbkdf2_sha256${_PBKDF2_ITERS}${salt}${dk.hex()}"


def verify_passcode(passcode: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("pbkdf2_sha256$"):
        return False
    parts = stored.split("$")
    if len(parts) != 4:
        return False
    try:
        iters = int(parts[1])
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), parts[2].encode("ascii"), iters)
    return hmac.compare_digest(dk.hex(), parts[3])


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="sourdough-session-v1")


def sign_session(workspace_id: UUID, user_id: UUID) -> str:
    return _serializer().dumps({"ws": str(workspace_id), "uid": str(user_id)})


def verify_session(token: str) -> tuple[UUID, UUID] | None:
    try:
        data = _serializer().loads(token, max_age=SESSION_MAX_AGE)
        return (UUID(data["ws"]), UUID(data["uid"]))
    except (BadSignature, SignatureExpired, KeyError, ValueError, TypeError):
        return None


def client_ip_from_request(request: Any) -> str:
    """Return the direct peer IP for rate-limit bucketing (never trusts spoofable headers)."""
    return str(getattr(getattr(request, "client", None), "host", None) or "unknown")


def check_auth_rate_limit(
    scope: str, key: str, *, limit: int | None = None, window_seconds: int = 60
) -> tuple[bool, int]:
    """Postgres fixed-window rate limiter for unauthenticated auth/registration routes."""
    cap = get_settings().auth_rate_limit if limit is None else limit
    if cap <= 0:
        return (True, 0)
    win = max(1, int(window_seconds))
    now = time.time()
    start = math.floor(now / win) * win
    window = datetime.fromtimestamp(start, UTC)
    retry = max(1, math.ceil(start + win - now))
    bucket = f"{scope}:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:32]}"
    try:
        with db.system_tx() as conn:
            row = conn.execute(
                """INSERT INTO auth_rate_bucket (bucket_key, window_start, hits)
                   VALUES (%s, %s, 1)
                   ON CONFLICT (bucket_key, window_start)
                   DO UPDATE SET hits = auth_rate_bucket.hits + 1
                   RETURNING hits, (xmax = 0) AS opened""",
                (bucket, window),
            ).fetchone()
            assert row is not None
            if row["opened"]:
                conn.execute(
                    "DELETE FROM auth_rate_bucket WHERE bucket_key = %s AND window_start < %s",
                    (bucket, window),
                )
            return (int(row["hits"]) <= cap, retry)
    except Exception:
        log.warning("Auth rate limit failed open for scope=%s", scope)
        return (True, 0)


def enforce_auth_rate_limit(
    scope: str, key: str, *, limit: int | None = None, window_seconds: int = 60
) -> None:
    """Enforce `check_auth_rate_limit`, raising HTTP 429 `ApiError` when exceeded."""
    allowed, retry = check_auth_rate_limit(scope, key, limit=limit, window_seconds=window_seconds)
    if not allowed:
        raise ApiError(
            429, "rate_limited", f"Too many requests; retry in {retry}s", details={"retry_after": retry}
        )


def list_workspace_ids() -> list[UUID]:
    """List all workspace IDs ordered by creation time (used by background action sweeper)."""
    with db.system_tx() as conn:
        rows = conn.execute("SELECT id FROM workspace ORDER BY created_at ASC").fetchall()
    return [row["id"] for row in rows]


def _resolve_or_create_user(
    conn: db.Conn, *, email: str | None, display_name: str, passcode: str
) -> dict[str, Any]:
    clean_email = email.strip().lower() if email and email.strip() else None
    clean_name = display_name.strip() or "Owner"
    if clean_email is not None:
        existing = conn.execute(
            "SELECT id, email, display_name, passcode_hash FROM user_account WHERE lower(email) = %s FOR UPDATE",
            (clean_email,),
        ).fetchone()
        if existing is not None:
            if not verify_passcode(passcode, existing["passcode_hash"]):
                raise conflict(
                    "An account with that email already exists with a different passcode",
                    code="email_taken",
                )
            return {k: existing[k] for k in ("id", "email", "display_name")}
    try:
        user = conn.execute(
            "INSERT INTO user_account (email, display_name, passcode_hash) VALUES (%s, %s, %s) RETURNING id, email, display_name",
            (clean_email, clean_name, hash_passcode(passcode)),
        ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise conflict("An account with that email already exists", code="email_taken") from None
    assert user is not None
    return dict(user)


def create_workspace_with_owner(
    *, slug: str, name: str, owner_name: str, passcode: str, email: str | None = None
) -> dict[str, Any]:
    """Bootstrap a workspace and its founding human owner (supports multi-workspace email)."""
    clean_slug = slug.strip().lower()
    if not clean_slug or not name.strip() or not passcode:
        raise bad_request("Workspace slug, name, and passcode are required")
    with db.system_tx() as conn:
        if conn.execute("SELECT 1 FROM workspace WHERE slug = %s", (clean_slug,)).fetchone():
            raise conflict(f"Workspace slug '{clean_slug}' already exists", code="slug_taken")
        try:
            ws = conn.execute(
                "INSERT INTO workspace (slug, name) VALUES (%s, %s) RETURNING id, slug, name",
                (clean_slug, name.strip()),
            ).fetchone()
        except psycopg.errors.UniqueViolation:
            raise conflict(f"Workspace slug '{clean_slug}' already exists", code="slug_taken") from None
        assert ws is not None
        user = _resolve_or_create_user(
            conn, email=email, display_name=owner_name.strip() or "Owner", passcode=passcode
        )
        conn.execute(
            "INSERT INTO workspace_member (workspace_id, user_id, role) VALUES (%s, %s, 'owner')",
            (ws["id"], user["id"]),
        )
        return {"workspace": dict(ws), "user": user}


def authenticate_passcode(slug: str, display_name_or_email: str, passcode: str) -> Actor:
    """Verify workspace member passcode across all matching identities in the workspace."""
    ident = display_name_or_email.strip().lower()
    with db.system_tx() as conn:
        rows = conn.execute(
            """SELECT w.id AS workspace_id, u.id AS user_id, u.display_name, u.passcode_hash, m.role
               FROM workspace w
               JOIN workspace_member m ON m.workspace_id = w.id
               JOIN user_account u ON u.id = m.user_id
               WHERE w.slug = %s AND (lower(u.email) = %s OR lower(u.display_name) = %s)
               ORDER BY (COALESCE(lower(u.email), '') = %s) DESC, m.joined_at ASC""",
            (slug.strip().lower(), ident, ident, ident),
        ).fetchall()
    for row in rows:
        if verify_passcode(passcode, row["passcode_hash"]):
            return Actor.human(
                workspace_id=row["workspace_id"], user_id=row["user_id"],
                name=row["display_name"], member_role=row["role"],
            )
    raise unauthorized("Invalid workspace credentials")


def authenticate_cookie(cookie_value: str | None) -> Actor | None:
    if not cookie_value:
        return None
    parsed = verify_session(cookie_value)
    if parsed is None:
        return None
    workspace_id, user_id = parsed
    with db.system_tx() as conn:
        row = conn.execute(
            """SELECT u.display_name, m.role FROM workspace_member m
               JOIN user_account u ON u.id = m.user_id
               WHERE m.workspace_id = %s AND m.user_id = %s""",
            (workspace_id, user_id),
        ).fetchone()
    if row is None:
        return None
    return Actor.human(
        workspace_id=workspace_id, user_id=user_id, name=row["display_name"], member_role=row["role"]
    )


def actor_from_headers_and_cookies(
    *, authorization: str | None, session_cookie: str | None
) -> Actor | None:
    """Resolve an authenticated human (session cookie) or agent (Bearer token)."""
    if authorization and authorization.lower().startswith("bearer "):
        return authenticate_bearer(authorization[7:].strip())
    return authenticate_cookie(session_cookie)


def create_invite(
    actor: Actor, *, role: MemberRole = "member", ttl_hours: int = 72
) -> dict[str, Any]:
    if not actor.is_admin or actor.user_id is None:
        raise human_only("Only a workspace owner or admin can create invites")
    if role == "owner":
        raise bad_request("Invites cannot grant owner role")
    raw_token = f"sdi_{secrets.token_urlsafe(24)}"
    expires_at = datetime.now(UTC) + timedelta(hours=max(1, min(ttl_hours, 720)))
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = conn.execute(
            """INSERT INTO workspace_invite (workspace_id, token_hash, role, created_by, expires_at)
               VALUES (%s, %s, %s, %s, %s) RETURNING id, role, expires_at""",
            (actor.workspace_id, hash_secret(raw_token), role, actor.user_id, expires_at),
        ).fetchone()
        assert row is not None
        audit.record(
            conn, actor, authority="human", event_type="workspace.invite_created",
            target_table="workspace_invite", target_id=row["id"], payload={"role": role},
        )
    return {"invite_id": row["id"], "token": raw_token, "role": role, "expires_at": expires_at}


def redeem_invite(
    *, token: str, display_name: str, passcode: str, email: str | None = None
) -> Actor:
    """Join an existing workspace with a one-time invite link."""
    if not display_name.strip() or not passcode:
        raise bad_request("Display name and passcode are required")
    with db.system_tx() as conn:
        inv = conn.execute(
            "SELECT id, workspace_id, role, expires_at, redeemed_at FROM workspace_invite WHERE token_hash = %s FOR UPDATE",
            (hash_secret(token.strip()),),
        ).fetchone()
        if inv is None or inv["redeemed_at"] is not None or inv["expires_at"] < datetime.now(UTC):
            raise bad_request("Invite is invalid or expired", code="invalid_invite")
        user = _resolve_or_create_user(conn, email=email, display_name=display_name, passcode=passcode)
        if conn.execute(
            "SELECT 1 FROM workspace_member WHERE workspace_id = %s AND user_id = %s",
            (inv["workspace_id"], user["id"]),
        ).fetchone():
            raise conflict("Account is already a member of this workspace", code="already_member")
        conn.execute(
            "INSERT INTO workspace_member (workspace_id, user_id, role) VALUES (%s, %s, %s)",
            (inv["workspace_id"], user["id"], inv["role"]),
        )
        conn.execute(
            "UPDATE workspace_invite SET redeemed_by = %s, redeemed_at = now() WHERE workspace_id = %s AND id = %s",
            (user["id"], inv["workspace_id"], inv["id"]),
        )
        return Actor.human(
            workspace_id=inv["workspace_id"], user_id=user["id"],
            name=user["display_name"], member_role=inv["role"],
        )


def _validate_agent_role(actor: Actor, role_slug: str | None) -> str | None:
    clean_role = role_slug.strip() if isinstance(role_slug, str) and role_slug.strip() else None
    if roles.list_roles():
        if clean_role is None and not actor.is_admin:
            raise forbidden(
                "Only a workspace admin can mint a roleless agent when roles are defined",
                code="role_required",
            )
        if clean_role is not None and roles.get_role(clean_role) is None:
            raise bad_request(f"Unknown agent role '{clean_role}'", code="unknown_role")
    return clean_role


def create_agent_and_token(
    actor: Actor,
    *,
    agent_name: str,
    role_slug: str | None = None,
    ttl_days: int | None = None,
    rotate: bool = False,
) -> dict[str, Any]:
    """Create an agent identity (or explicitly rotate an active one) and mint a Bearer token."""
    if not actor.is_human or actor.user_id is None:
        raise human_only("Only a human member can mint agent tokens")
    if not actor.can_manage_agents:
        raise forbidden("Workspace guests cannot manage agents")
    clean_name = agent_name.strip()[:80]
    if not clean_name:
        raise bad_request("Agent name is required")
    clean_role = _validate_agent_role(actor, role_slug)
    raw_token = f"sdt_{secrets.token_urlsafe(32)}"
    expires_at = datetime.now(UTC) + timedelta(days=ttl_days) if ttl_days else None

    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        existing = conn.execute(
            "SELECT id, owner_user_id, name, role_slug, revoked_at FROM agent_identity WHERE name = %s FOR UPDATE",
            (clean_name,),
        ).fetchone()
        if existing is not None:
            if existing["revoked_at"] is not None:
                raise conflict(f"Agent '{clean_name}' was revoked and cannot be reused", code="agent_revoked")
            if not rotate:
                raise conflict(f"Agent '{clean_name}' already exists", code="agent_name_taken")
            if not actor.is_admin and existing["owner_user_id"] != actor.user_id:
                raise forbidden("Only the agent owner or an admin can rotate this agent")
            if clean_role != existing["role_slug"]:
                raise conflict("Cannot change an existing agent's role during rotation", code="role_change_forbidden")
            agent: dict[str, Any] = {k: existing[k] for k in ("id", "name", "role_slug")}
            event_type = "agent.token_rotated"
        else:
            try:
                inserted = conn.execute(
                    "INSERT INTO agent_identity (workspace_id, owner_user_id, name, role_slug) VALUES (%s, %s, %s, %s) RETURNING id, name, role_slug",
                    (actor.workspace_id, actor.user_id, clean_name, clean_role),
                ).fetchone()
            except psycopg.errors.UniqueViolation:
                raise conflict(f"Agent '{clean_name}' already exists", code="agent_name_taken") from None
            assert inserted is not None
            agent = dict(inserted)
            event_type = "agent.token_minted"
        audit.record(
            conn, actor, authority="human", event_type=event_type, target_table="agent_identity",
            target_id=agent["id"], payload={"agent_name": clean_name, "role_slug": agent["role_slug"]},
        )
    with db.system_tx() as conn:
        conn.execute(
            "INSERT INTO api_token (token_hash, workspace_id, user_id, agent_id, expires_at) VALUES (%s, %s, %s, %s, %s)",
            (hash_secret(raw_token), actor.workspace_id, actor.user_id, agent["id"], expires_at),
        )
    return {"agent": agent, "token": raw_token, "expires_at": expires_at}


def authenticate_bearer(raw_token: str) -> Actor | None:
    """Resolve an active Bearer token (OAuth access token or minted agent token) into an Actor."""
    if not raw_token:
        return None
    with db.system_tx() as conn:
        row = conn.execute(
            """SELECT t.workspace_id, t.user_id, t.agent_id, t.expires_at, t.revoked_at,
                      a.name AS agent_name, a.role_slug, a.revoked_at AS agent_revoked_at,
                      a.last_seen_at, m.role AS member_role, g.revoked_at AS grant_revoked_at
               FROM api_token t
               JOIN workspace_member m ON m.workspace_id = t.workspace_id AND m.user_id = t.user_id
               LEFT JOIN agent_identity a ON a.workspace_id = t.workspace_id AND a.id = t.agent_id
               LEFT JOIN oauth_grant g ON g.workspace_id = t.workspace_id AND g.id = t.grant_id
               WHERE t.token_hash = %s""",
            (hash_secret(raw_token),),
        ).fetchone()
        if row is None:
            return None
        now = datetime.now(UTC)
        if (
            row["revoked_at"] is not None
            or row["agent_revoked_at"] is not None
            or row["grant_revoked_at"] is not None
            or (row["expires_at"] is not None and row["expires_at"] <= now)
        ):
            return None
        if row["agent_id"] is not None:
            last_seen = row["last_seen_at"]
            if last_seen is None or (now - last_seen) >= timedelta(seconds=_LAST_SEEN_THROTTLE_SECONDS):
                conn.execute(
                    """UPDATE agent_identity SET last_seen_at = now()
                       WHERE workspace_id = %s AND id = %s
                         AND (last_seen_at IS NULL OR last_seen_at < now() - interval '60 seconds')""",
                    (row["workspace_id"], row["agent_id"]),
                )
            return Actor.agent(
                workspace_id=row["workspace_id"], user_id=row["user_id"], agent_id=row["agent_id"],
                name=row["agent_name"] or "agent", member_role=row["member_role"], role_slug=row["role_slug"],
            )
    return None


def revoke_agent(actor: Actor, agent_id: UUID) -> None:
    """Revoke an agent identity, its OAuth grants/refresh tokens, and all minted API tokens."""
    if not actor.is_human or actor.user_id is None:
        raise human_only("Only a human member can revoke an agent")
    if not actor.can_manage_agents:
        raise forbidden("Workspace guests cannot manage agents")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = conn.execute(
            "SELECT id, owner_user_id, name FROM agent_identity WHERE id = %s FOR UPDATE", (agent_id,)
        ).fetchone()
        if row is None:
            raise not_found("Agent not found")
        if not actor.is_admin and row["owner_user_id"] != actor.user_id:
            raise forbidden("Only the agent owner or a workspace admin can revoke this agent")
        conn.execute("UPDATE agent_identity SET revoked_at = COALESCE(revoked_at, now()) WHERE id = %s", (agent_id,))
        conn.execute("UPDATE oauth_grant SET revoked_at = now() WHERE agent_id = %s AND revoked_at IS NULL", (agent_id,))
        audit.record(
            conn, actor, authority="human", event_type="agent.revoked",
            target_table="agent_identity", target_id=agent_id, payload={"agent_name": row["name"]},
        )
    with db.system_tx() as conn:
        conn.execute(
            "UPDATE api_token SET revoked_at = now() WHERE workspace_id = %s AND agent_id = %s AND revoked_at IS NULL",
            (actor.workspace_id, agent_id),
        )
        conn.execute(
            """UPDATE oauth_refresh_token SET revoked_at = now()
               WHERE workspace_id = %s AND revoked_at IS NULL
                 AND grant_id IN (SELECT id FROM oauth_grant WHERE workspace_id = %s AND agent_id = %s)""",
            (actor.workspace_id, actor.workspace_id, agent_id),
        )
