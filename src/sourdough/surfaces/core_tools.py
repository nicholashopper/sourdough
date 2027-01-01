"""Workspace substrate MCP tools (`kb_search`, `kb_create`, `action_list`, `audit_list`, `help`).

Note: no `approve_action` tool is ever registered. Human approval happens only via human routes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from sourdough.core import actions, audit, db, kb, roles, workspaces
from sourdough.core.actor import Actor
from sourdough.core.mcp import ToolSpec, list_tools, register_tool

_OPERATE_SKILL_PATH = Path(__file__).resolve().parent.parent / "skills" / "operate" / "SKILL.md"


def _kb_search(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "")
    kind = str(args["kind"]) if args.get("kind") else None
    limit = int(args.get("limit") or 10)
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        items = kb.search_items(conn, query, kind=kind, limit=limit)
    return {"items": items}


def _kb_create(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    vis_raw = str(args.get("visibility") or "workspace")
    vis: Literal["workspace", "private"] = "private" if vis_raw == "private" else "workspace"
    tags = args.get("tags")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        item = kb.create_item(
            conn,
            actor,
            title=str(args.get("title") or ""),
            body=str(args.get("body") or ""),
            kind=str(args.get("kind") or "fact"),
            visibility=vis,
            tags=list(tags) if isinstance(tags, list) else [],
        )
    return {"item": item}


def _action_list(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    status = str(args["status"]) if args.get("status") else None
    limit = int(args.get("limit") or 25)
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        items = actions.list_actions(conn, status=status, limit=limit)
    return {"actions": items}


def _audit_list(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    raw_event = args.get("event_type")
    event_type = str(raw_event).strip() if raw_event else None
    limit = max(1, min(int(args.get("limit") or 50), 200))
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        if event_type:
            rows = conn.execute(
                """SELECT id, actor_kind, actor_name, user_id, authority, event_type,
                          target_table, target_id, request_id, decision_trace, payload, created_at
                   FROM audit_log
                   WHERE event_type = %s
                   ORDER BY created_at DESC, id DESC
                   LIMIT %s""",
                (event_type, limit),
            ).fetchall()
            events = [dict(r) for r in rows]
        else:
            events = [dict(r) for r in audit.list_recent(conn, limit=limit)]
    return {"events": events}


def _help(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    detail = str(args.get("detail") or "summary")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = workspaces.get_workspace_state(conn, actor.workspace_id)
    visible_tools = [
        t.name for t in list_tools() if roles.tool_allowed(actor.agent_role_slug, t.name)
    ]
    out: dict[str, Any] = {
        "workspace": {
            "slug": ws["slug"],
            "name": ws["name"],
            "paused": ws["paused"],
            "default_authority_mode": ws["default_authority_mode"],
            "review_everything": ws["review_everything"],
            "decision_provider": ws["decision_provider"],
        },
        "actor": {
            "kind": actor.kind,
            "name": actor.name,
            "role": actor.agent_role_slug,
        },
        "tools": visible_tools,
    }
    if detail == "skill" and _OPERATE_SKILL_PATH.is_file():
        out["skill"] = _OPERATE_SKILL_PATH.read_text(encoding="utf-8")
    return out


def register_core_tools() -> None:
    register_tool(
        ToolSpec(
            name="kb_search",
            description="Search shared workspace and caller-private knowledge base items.",
            read_only=True,
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "kind": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                },
            },
            handler=_kb_search,
        )
    )
    register_tool(
        ToolSpec(
            name="kb_create",
            description="Store a new knowledge base item (agent entries start as drafts until confirmed).",
            input_schema={
                "type": "object",
                "required": ["title", "body"],
                "properties": {
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "kind": {"type": "string"},
                    "visibility": {"type": "string", "enum": ["workspace", "private"]},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
            },
            handler=_kb_create,
        )
    )
    register_tool(
        ToolSpec(
            name="action_list",
            description="List proposed, approved, completed, or failed actions in this workspace.",
            read_only=True,
            input_schema={
                "type": "object",
                "properties": {
                    "status": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                },
            },
            handler=_action_list,
        )
    )
    register_tool(
        ToolSpec(
            name="audit_list",
            description="List recent workspace audit log entries (actors, authority, targets, and decision traces).",
            read_only=True,
            input_schema={
                "type": "object",
                "properties": {
                    "event_type": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                },
            },
            handler=_audit_list,
        )
    )
    register_tool(
        ToolSpec(
            name="help",
            description="Inspect workspace authority mode, available tools, and optional runtime skill.",
            read_only=True,
            input_schema={
                "type": "object",
                "properties": {"detail": {"type": "string", "enum": ["summary", "skill"]}},
            },
            handler=_help,
        )
    )
