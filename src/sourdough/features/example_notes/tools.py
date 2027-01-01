"""MCP tool bindings for the flavorless `example_notes` reference slice."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sourdough.core.actor import Actor
from sourdough.core.errors import bad_request
from sourdough.core.mcp import ToolSpec, register_tool
from sourdough.features.example_notes import service


def _parse_uuid(raw: Any, field: str) -> UUID:
    try:
        return UUID(str(raw))
    except (ValueError, TypeError) as exc:
        raise bad_request(f"Invalid UUID for {field}") from exc


def _note_list(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    limit = int(args.get("limit") or 50)
    return {"notes": service.list_notes(actor, limit=limit)}


def _note_create(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    tags = args.get("tags")
    note = service.create_note(
        actor,
        title=str(args.get("title") or ""),
        body=str(args.get("body") or ""),
        tags=list(tags) if isinstance(tags, list) else [],
        pinned=bool(args.get("pinned", False)),
    )
    return {"note": note}


def _note_update(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    note_id = _parse_uuid(args.get("note_id"), "note_id")
    tags = args.get("tags")
    note = service.update_note(
        actor,
        note_id,
        title=str(args["title"]) if "title" in args and args["title"] is not None else None,
        body=str(args["body"]) if "body" in args and args["body"] is not None else None,
        tags=list(tags) if isinstance(tags, list) else None,
        pinned=bool(args["pinned"]) if "pinned" in args and args["pinned"] is not None else None,
    )
    return {"note": note}


def _note_propose_dispatch(actor: Actor, args: dict[str, Any]) -> dict[str, Any]:
    note_id = _parse_uuid(args.get("note_id"), "note_id")
    action = service.propose_dispatch(
        actor,
        note_id=note_id,
        recipient=str(args.get("recipient") or ""),
        summary=str(args.get("summary") or ""),
        require_review=bool(args.get("require_review", False)),
    )
    return {"action": action}


def register_tools() -> None:
    register_tool(
        ToolSpec(
            name="note_list",
            description="List workspace notes ordered by pinned status and recency.",
            read_only=True,
            input_schema={
                "type": "object",
                "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 200}},
            },
            handler=_note_list,
        )
    )
    register_tool(
        ToolSpec(
            name="note_create",
            description="Create a workspace note directly (audited immediately).",
            input_schema={
                "type": "object",
                "required": ["title"],
                "properties": {
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "pinned": {"type": "boolean"},
                },
            },
            handler=_note_create,
        )
    )
    register_tool(
        ToolSpec(
            name="note_update",
            description="Update a workspace note (marks any pending dispatches for this note stale).",
            input_schema={
                "type": "object",
                "required": ["note_id"],
                "properties": {
                    "note_id": {"type": "string"},
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "pinned": {"type": "boolean"},
                },
            },
            handler=_note_update,
        )
    )
    register_tool(
        ToolSpec(
            name="note_propose_dispatch",
            description="Propose dispatching a note summary to a recipient through the workspace authority dial.",
            input_schema={
                "type": "object",
                "required": ["note_id", "recipient", "summary"],
                "properties": {
                    "note_id": {"type": "string"},
                    "recipient": {"type": "string"},
                    "summary": {"type": "string"},
                    "require_review": {"type": "boolean"},
                },
            },
            handler=_note_propose_dispatch,
        )
    )
