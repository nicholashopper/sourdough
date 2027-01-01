"""Business logic + gated ActionKindSpec for the `example_notes` reference slice."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sourdough.core import actions, audit, db, hooks
from sourdough.core.actions import PolicyVerdict
from sourdough.core.actor import Actor
from sourdough.core.db import Conn
from sourdough.core.decisions import DecisionInput, DecisionProvider
from sourdough.core.errors import bad_request, forbidden, not_found
from sourdough.domain.decisions import DISPATCH_QUESTIONS
from sourdough.domain.policy import route_dispatch_decision, validate_outbound_message
from sourdough.features.example_notes import repo

ACTION_KIND_DISPATCH = "note.dispatch"


def _require_write(actor: Actor) -> None:
    if (actor.is_human and not actor.can_write) or actor.member_role == "guest":
        raise forbidden("Guest members have read-only workspace access")


def list_notes(actor: Actor, *, limit: int = 50) -> list[dict[str, Any]]:
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        return repo.list_notes(conn, limit=limit)


def list_dispatches(actor: Actor, *, limit: int = 30) -> list[dict[str, Any]]:
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        return repo.list_dispatches(conn, limit=limit)


def create_note(
    actor: Actor,
    *,
    title: str,
    body: str = "",
    tags: list[str] | None = None,
    pinned: bool = False,
) -> dict[str, Any]:
    _require_write(actor)
    clean_title = title.strip()[:200]
    if not clean_title:
        raise bad_request("Note title is required")
    clean_tags = [t.strip() for t in (tags or []) if t.strip()][:20]
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        note = repo.insert_note(
            conn,
            workspace_id=actor.workspace_id,
            title=clean_title,
            body=body.strip(),
            tags=clean_tags,
            pinned=pinned,
            created_by_kind=actor.kind,
            created_by_name=actor.name,
        )
        audit.record(
            conn,
            actor,
            authority="direct",
            event_type="note.created",
            target_table="workspace_note",
            target_id=note["id"],
            payload={"title": clean_title},
        )
        hooks.emit_after_commit("note.created", actor, {"note_id": str(note["id"])})
        return note


def update_note(
    actor: Actor,
    note_id: UUID,
    *,
    title: str | None = None,
    body: str | None = None,
    tags: list[str] | None = None,
    pinned: bool | None = None,
) -> dict[str, Any]:
    _require_write(actor)
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        clean_title = title.strip()[:200] if title is not None else None
        if clean_title is not None and not clean_title:
            raise bad_request("Note title cannot be blank")
        clean_tags = [t.strip() for t in tags if t.strip()][:20] if tags is not None else None
        updated = repo.update_note(
            conn,
            note_id,
            title=clean_title,
            body=body.strip() if body is not None else None,
            tags=clean_tags,
            pinned=pinned,
        )
        if updated is None:
            raise not_found("Note not found")
        stale_count = actions.invalidate_by_correlation(conn, actor, [f"note:{note_id}"])
        audit.record(
            conn,
            actor,
            authority="direct",
            event_type="note.updated",
            target_table="workspace_note",
            target_id=note_id,
            payload={"invalidated_actions": stale_count},
        )
        return updated


def delete_note(actor: Actor, note_id: UUID) -> None:
    _require_write(actor)
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        actions.invalidate_by_correlation(conn, actor, [f"note:{note_id}"])
        if not repo.delete_note(conn, note_id):
            raise not_found("Note not found")
        audit.record(
            conn,
            actor,
            authority="direct",
            event_type="note.deleted",
            target_table="workspace_note",
            target_id=note_id,
        )


def check_dispatch_rules(conn: Conn, _actor: Actor, payload: dict[str, Any]) -> PolicyVerdict:
    """Fast deterministic validation for `note.dispatch` (Layer 2 rules + `workspace_note` lookup)."""
    raw_note_id = payload.get("note_id")
    if not raw_note_id:
        return PolicyVerdict("block", "note_id is required", "missing_note_id")

    base_verdict = validate_outbound_message(payload)
    if base_verdict.outcome == "block":
        return base_verdict

    try:
        parsed_note_id = UUID(str(raw_note_id))
    except (ValueError, TypeError):
        return PolicyVerdict("block", "note_id must be a valid UUID", "invalid_note_id")

    if not repo.note_exists(conn, parsed_note_id):
        return PolicyVerdict(
            "block", "Referenced note does not exist in this workspace", "note_not_found"
        )
    return base_verdict


def _canonical_dispatch(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "note_id": str(payload.get("note_id") or "").strip(),
        "recipient": str(payload.get("recipient") or "").strip(),
        "summary": str(payload.get("summary") or "").strip(),
    }
    if payload.get("require_review"):
        out["require_review"] = True
    return out


def _execute_dispatch(actor: Actor, payload: dict[str, Any]) -> dict[str, Any]:
    """Local Hello World executor: records a durable dispatch row inside a fresh tx()."""
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = repo.insert_dispatch(
            conn,
            workspace_id=actor.workspace_id,
            note_id=UUID(str(payload["note_id"])),
            recipient=str(payload["recipient"]),
            summary=str(payload["summary"]),
            dispatched_by=actor.name,
        )
    return {
        "dispatch_id": str(row["id"]),
        "note_id": str(row["note_id"]),
        "recipient": row["recipient"],
        "dispatched_at": row["dispatched_at"].isoformat(),
    }


DISPATCH_ACTION_SPEC = actions.ActionKindSpec(
    kind=ACTION_KIND_DISPATCH,
    default_authority=None,  # Inherits workspace default_authority_mode
    undo_seconds=10,
    required_approvals=2,
    canonical_payload=_canonical_dispatch,
    deterministic_policy=check_dispatch_rules,
    decision_input=lambda p: DecisionInput(text=f"To: {p['recipient']}\n\n{p['summary']}"),
    decision_questions=DISPATCH_QUESTIONS,
    decision_router=route_dispatch_decision,
    correlation_keys=lambda p: [f"note:{p['note_id']}"],
    executor=_execute_dispatch,
)


def propose_dispatch(
    actor: Actor,
    *,
    note_id: UUID,
    recipient: str,
    summary: str,
    require_review: bool = False,
    authority_override: actions.AuthorityMode | None = None,
    decision_provider: DecisionProvider | None = None,
) -> dict[str, Any]:
    _require_write(actor)
    payload: dict[str, Any] = {
        "note_id": str(note_id),
        "recipient": recipient,
        "summary": summary,
    }
    if require_review:
        payload["require_review"] = True
    return actions.propose_action(
        actor,
        ACTION_KIND_DISPATCH,
        payload,
        title=f"Dispatch note to {recipient.strip()}",
        authority_override=authority_override,
        decision_provider=decision_provider,
    )


def register_actions() -> None:
    actions.register_action_kind(DISPATCH_ACTION_SPEC)
