"""Workspace state, Pause brake, authority dial settings, and member/agent listing."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sourdough.core import audit, db
from sourdough.core.actor import Actor
from sourdough.core.db import Conn
from sourdough.core.errors import bad_request, human_only, not_found

AuthorityMode = Literal["auto", "rule_escalated", "approve", "quorum"]
VALID_AUTHORITY_MODES: frozenset[str] = frozenset({"auto", "rule_escalated", "approve", "quorum"})
VALID_PROVIDERS: frozenset[str] = frozenset(
    {"none", "gemini", "jev", "openai", "local_clef", "custom_http"}
)

_WS_COLS = (
    "id, slug, name, paused, policy_gen, default_authority_mode, "
    "review_everything, decision_provider, settings"
)


def get_workspace_state(conn: Conn, workspace_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        f"SELECT {_WS_COLS} FROM workspace WHERE id = %s",
        (workspace_id,),
    ).fetchone()
    if row is None:
        raise not_found("Workspace not found")
    return dict(row)


def set_workspace_paused(actor: Actor, *, paused: bool) -> dict[str, Any]:
    if not actor.is_admin:
        raise human_only("Only a workspace owner or admin can pause or unpause execution")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = conn.execute(
            f"""UPDATE workspace
                SET paused = %s, policy_gen = policy_gen + 1, updated_at = now()
                WHERE id = %s
                RETURNING {_WS_COLS}""",
            (paused, actor.workspace_id),
        ).fetchone()
        assert row is not None
        audit.record(
            conn,
            actor,
            authority="human",
            event_type="workspace.paused" if paused else "workspace.unpaused",
            target_table="workspace",
            target_id=actor.workspace_id,
            payload={"paused": paused, "policy_gen": row["policy_gen"]},
        )
        return dict(row)


def update_workspace_authority(
    actor: Actor,
    *,
    default_authority_mode: AuthorityMode | None = None,
    review_everything: bool | None = None,
    decision_provider: str | None = None,
    settings_patch: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not actor.is_admin:
        raise human_only("Only a workspace owner or admin can change execution authority settings")
    if default_authority_mode is not None and default_authority_mode not in VALID_AUTHORITY_MODES:
        raise bad_request(f"Unsupported authority mode: {default_authority_mode}")
    if decision_provider is not None and decision_provider not in VALID_PROVIDERS:
        raise bad_request(f"Unsupported decision provider: {decision_provider}")

    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = get_workspace_state(conn, actor.workspace_id)
        mode = default_authority_mode or ws["default_authority_mode"]
        rev = ws["review_everything"] if review_everything is None else review_everything
        prov = decision_provider if decision_provider is not None else ws["decision_provider"]
        merged = dict(ws["settings"] or {})
        if settings_patch:
            merged.update(settings_patch)
        row = conn.execute(
            f"""UPDATE workspace
                SET default_authority_mode = %s,
                    review_everything = %s,
                    decision_provider = %s,
                    settings = %s,
                    policy_gen = policy_gen + 1,
                    updated_at = now()
                WHERE id = %s
                RETURNING {_WS_COLS}""",
            (mode, rev, prov, db.jsonb(merged), actor.workspace_id),
        ).fetchone()
        assert row is not None
        audit.record(
            conn,
            actor,
            authority="human",
            event_type="workspace.authority_updated",
            target_table="workspace",
            target_id=actor.workspace_id,
            payload={
                "default_authority_mode": mode,
                "review_everything": rev,
                "decision_provider": prov,
                "policy_gen": row["policy_gen"],
            },
        )
        return dict(row)


def list_members(conn: Conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT m.user_id, u.display_name, u.email, m.role, m.joined_at
           FROM workspace_member m
           JOIN user_account u ON u.id = m.user_id
           ORDER BY m.joined_at ASC"""
    ).fetchall()
    return [dict(r) for r in rows]


def list_agents(conn: Conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT id, owner_user_id, name, role_slug, created_at, last_seen_at, revoked_at
           FROM agent_identity
           ORDER BY created_at DESC"""
    ).fetchall()
    return [dict(r) for r in rows]
