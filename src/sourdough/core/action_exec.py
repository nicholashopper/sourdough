"""Action claim, out-of-transaction execution, uncertain delivery freeze, sweeper, and resolution."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sourdough.core import audit, db, hooks, roles
from sourdough.core.action_specs import ActionKindSpec, UncertainExecutionError, get_action_kind
from sourdough.core.actor import Actor
from sourdough.core.errors import ApiError, conflict, forbidden, human_only, not_found
from sourdough.core.workspaces import get_workspace_state

log = logging.getLogger(__name__)

_LEASE_EXPIRED_DETAIL = (
    "Execution lease expired before completion; verify remote state before resolving"
)


def _mark_terminal(
    actor: Actor,
    claimed: dict[str, Any],
    authority: Literal["policy_auto", "human", "quorum", "system"],
    status: str,
    uncertain: bool,
    detail: str,
    event_type: str,
) -> dict[str, Any]:
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = conn.execute(
            """UPDATE action_item
               SET status = %s, delivery_uncertain = %s, error_detail = %s,
                   claim_token = NULL, claim_expires_at = NULL, updated_at = now()
               WHERE id = %s AND claim_token = %s RETURNING *""",
            (status, uncertain, detail, claimed["id"], claimed["claim_token"]),
        ).fetchone()
        if row is None:
            log.warning("Action %s lease lost before marking %s", claimed["id"], status)
            current = conn.execute(
                "SELECT * FROM action_item WHERE id = %s", (claimed["id"],)
            ).fetchone()
            if current is None:
                raise not_found("Action not found")
            return dict(current)
        audit.record(
            conn,
            actor,
            authority=authority,
            event_type=event_type,
            target_table="action_item",
            target_id=claimed["id"],
            payload={"error": detail},
        )
        return dict(row)


def finish_claimed(
    actor: Actor,
    spec: ActionKindSpec,
    claimed: dict[str, Any],
    *,
    authority: Literal["policy_auto", "human", "quorum", "system"],
) -> dict[str, Any]:
    """Run `spec.executor` strictly outside any DB transaction and record final outcome."""
    if spec.executor is None:
        raise conflict("Action kind has no registered executor", code="no_executor")
    try:
        exec_result = spec.executor(actor, dict(claimed["payload"]))
    except UncertainExecutionError as exc:
        return _mark_terminal(
            actor,
            claimed,
            authority,
            "uncertain",
            True,
            str(exc)[:500],
            "action.delivery_uncertain",
        )
    except Exception as exc:
        return _mark_terminal(
            actor, claimed, authority, "failed", False, str(exc)[:500], "action.failed"
        )

    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = conn.execute(
            """UPDATE action_item
               SET status = 'completed', result = %s,
                   claim_token = NULL, claim_expires_at = NULL, updated_at = now()
               WHERE id = %s AND claim_token = %s RETURNING *""",
            (db.jsonb(exec_result), claimed["id"], claimed["claim_token"]),
        ).fetchone()
        if row is None:
            log.warning("Action %s lease lost before recording completion", claimed["id"])
            current = conn.execute(
                "SELECT * FROM action_item WHERE id = %s", (claimed["id"],)
            ).fetchone()
            if current is None:
                raise not_found("Action not found")
            return dict(current)
        audit.record(
            conn,
            actor,
            authority=authority,
            event_type="action.completed",
            target_table="action_item",
            target_id=claimed["id"],
            payload={"kind": claimed["kind"]},
        )
        hooks.emit_after_commit(
            "action.completed",
            actor,
            {"action_id": str(claimed["id"]), "kind": claimed["kind"], "result": exec_result},
        )
        return dict(row)


def execute_approved_action(
    actor: Actor, action_id: UUID, *, ignore_undo_window: bool = False
) -> dict[str, Any]:
    """Claim and run one approved action after re-verifying hash, policy_gen, pause, and uncertainty."""
    if ignore_undo_window and not actor.can_approve:
        raise human_only("Only a human member can skip the Undo window")
    if actor.is_guest or actor.member_role == "guest":
        raise forbidden("Guest members have read-only workspace access")

    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = get_workspace_state(conn, actor.workspace_id)
        if ws["paused"]:
            raise conflict(
                "Workspace is paused; refusing to execute approved action", code="workspace_paused"
            )
        item = conn.execute(
            "SELECT * FROM action_item WHERE id = %s FOR UPDATE", (action_id,)
        ).fetchone()
        if item is None:
            raise not_found("Action not found")
        if actor.kind == "agent" and not roles.action_kind_allowed(
            actor.agent_role_slug, item["kind"]
        ):
            raise forbidden(
                f"Role '{actor.agent_role_slug}' may not execute action kind '{item['kind']}'"
            )
        if item["delivery_uncertain"] or item["status"] == "uncertain":
            raise conflict(
                "Action has uncertain delivery; human resolution required",
                code="delivery_uncertain",
            )
        if item["status"] != "approved":
            raise conflict(f"Action is '{item['status']}', not 'approved'", code="invalid_state")
        if item["approved_hash"] != item["bound_hash"]:
            raise conflict("Approved hash no longer matches payload hash", code="hash_mismatch")
        if int(item["policy_gen"]) != int(ws["policy_gen"]):
            raise conflict("Workspace policy changed after approval", code="policy_changed")
        if not ignore_undo_window and item["undo_until"] and item["undo_until"] > datetime.now(UTC):
            raise conflict("Undo window is still open", code="undo_window_open")

        spec = get_action_kind(item["kind"])
        if spec.executor is None:
            raise conflict("Action kind has no registered executor", code="no_executor")

        claim_tok = uuid4()
        claim_exp = datetime.now(UTC) + timedelta(minutes=5)
        claimed = conn.execute(
            """UPDATE action_item
               SET status = 'executing', claim_token = %s, claim_expires_at = %s, updated_at = now()
               WHERE id = %s RETURNING *""",
            (claim_tok, claim_exp, action_id),
        ).fetchone()
        assert claimed is not None
        claimed_dict = dict(claimed)

    auth_label: Literal["human", "quorum"] = (
        "quorum" if int(claimed_dict["required_approvals"]) > 1 else "human"
    )
    return finish_claimed(actor, spec, claimed_dict, authority=auth_label)


def resolve_uncertain_action(
    actor: Actor, action_id: UUID, *, resolution: Literal["completed", "failed"], note: str = ""
) -> dict[str, Any]:
    """Human-only resolution of a `delivery_uncertain` item so it is never auto-retried."""
    if not actor.is_human:
        raise human_only("Only a human member can settle an uncertain delivery")
    if not actor.can_approve:
        raise forbidden("Guest members have read-only access and cannot resolve uncertain actions")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = conn.execute(
            """UPDATE action_item
               SET status = %s, delivery_uncertain = false, error_detail = %s, updated_at = now()
               WHERE id = %s AND status = 'uncertain' AND delivery_uncertain = true RETURNING *""",
            (resolution, note or None, action_id),
        ).fetchone()
        if row is None:
            raise not_found("Uncertain action not found")
        audit.record(
            conn,
            actor,
            authority="human",
            event_type="action.uncertain_resolved",
            target_table="action_item",
            target_id=action_id,
            payload={"resolution": resolution, "note": note},
        )
        return dict(row)


def _reap_expired_leases(workspace_id: UUID, sweeper: Actor) -> int:
    """Freeze expired `executing` claims as `uncertain` (never auto-retries crashed runs)."""
    with db.workspace_context(workspace_id, None), db.tx() as conn:
        expired = conn.execute(
            """UPDATE action_item
               SET status = 'uncertain',
                   delivery_uncertain = true,
                   error_detail = %s,
                   claim_token = NULL,
                   claim_expires_at = NULL,
                   updated_at = now()
               WHERE status = 'executing'
                 AND claim_expires_at IS NOT NULL
                 AND claim_expires_at < now()
               RETURNING id, kind""",
            (_LEASE_EXPIRED_DETAIL,),
        ).fetchall()
        for row in expired:
            audit.record(
                conn,
                sweeper,
                authority="system",
                event_type="action.lease_expired_uncertain",
                target_table="action_item",
                target_id=row["id"],
                payload={"kind": row["kind"]},
            )
        return len(expired)


def _claim_next_due(
    workspace_id: UUID, skipped_ids: set[UUID]
) -> tuple[dict[str, Any] | None, ActionKindSpec | None, int, bool]:
    """Claim one due approved action inside a short tx; returns `(claimed, spec, skipped, more)`."""
    batch_size = 25
    with db.workspace_context(workspace_id, None), db.tx() as conn:
        ws = conn.execute(
            "SELECT paused, policy_gen FROM workspace WHERE id = %s",
            (workspace_id,),
        ).fetchone()
        if ws is None or ws["paused"]:
            return (None, None, 0, False)
        candidates = conn.execute(
            """SELECT * FROM action_item
               WHERE status = 'approved'
                 AND delivery_uncertain = false
                 AND approved_hash = bound_hash
                 AND policy_gen = %s
                 AND (undo_until IS NULL OR undo_until <= now())
                 AND NOT (id = ANY(%s::uuid[]))
               ORDER BY created_at ASC
               FOR UPDATE SKIP LOCKED
               LIMIT %s""",
            (int(ws["policy_gen"]), list(skipped_ids), batch_size),
        ).fetchall()
        if not candidates:
            return (None, None, 0, False)

        skipped_here = 0
        for cand in candidates:
            try:
                spec = get_action_kind(cand["kind"])
            except ApiError:
                spec = None
            if spec is None or spec.executor is None:
                skipped_ids.add(cand["id"])
                skipped_here += 1
                continue
            claim_tok = uuid4()
            claim_exp = datetime.now(UTC) + timedelta(minutes=5)
            claimed = conn.execute(
                """UPDATE action_item
                   SET status = 'executing',
                       claim_token = %s,
                       claim_expires_at = %s,
                       updated_at = now()
                   WHERE id = %s RETURNING *""",
                (claim_tok, claim_exp, cand["id"]),
            ).fetchone()
            assert claimed is not None
            return (dict(claimed), spec, skipped_here, True)

        return (None, None, skipped_here, len(candidates) == batch_size)


def sweep_workspace_actions(workspace_id: UUID, *, limit: int = 20) -> dict[str, int]:
    """Reap expired execution leases and execute due approved actions for one workspace."""
    sweeper = Actor.system(workspace_id, name="sweeper")
    reaped = _reap_expired_leases(workspace_id, sweeper)

    bounded = max(0, min(limit, 100))
    skipped_ids: set[UUID] = set()
    executed = 0
    completed = 0
    failed = 0
    uncertain = 0
    skipped = 0

    while executed < bounded:
        claimed_dict, spec, skipped_here, has_more = _claim_next_due(workspace_id, skipped_ids)
        skipped += skipped_here
        if claimed_dict is None or spec is None:
            if not has_more:
                break
            continue
        auth_label: Literal["human", "quorum"] = (
            "quorum" if int(claimed_dict["required_approvals"]) > 1 else "human"
        )
        finished = finish_claimed(sweeper, spec, claimed_dict, authority=auth_label)
        executed += 1
        if finished["status"] == "completed":
            completed += 1
        elif finished["status"] == "uncertain":
            uncertain += 1
        else:
            failed += 1

    return {
        "reaped": reaped,
        "executed": executed,
        "completed": completed,
        "failed": failed,
        "uncertain": uncertain,
        "skipped": skipped,
    }


def sweep_all_workspaces(
    workspace_ids: Sequence[UUID], *, limit_per_workspace: int = 20
) -> dict[str, int]:
    """Sweep expired leases and due approved actions across all provided workspace IDs."""
    totals: dict[str, int] = {
        "workspaces": 0,
        "reaped": 0,
        "executed": 0,
        "completed": 0,
        "failed": 0,
        "uncertain": 0,
        "skipped": 0,
    }
    for ws_id in workspace_ids:
        try:
            res = sweep_workspace_actions(ws_id, limit=limit_per_workspace)
        except Exception:
            log.exception("Action sweep failed for workspace %s", ws_id)
            continue
        totals["workspaces"] += 1
        for key in ("reaped", "executed", "completed", "failed", "uncertain", "skipped"):
            totals[key] += res[key]
    return totals
