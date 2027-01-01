"""Governed action pipeline with configurable execution authority, quorum, and crash safety.

Non-negotiable meta-rule: non-human actors can never approve actions, weaken authority modes,
weaken decision thresholds, or unpause a workspace.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sourdough.core import audit, db, hooks, roles
from sourdough.core.action_exec import (
    execute_approved_action,
    finish_claimed,
    resolve_uncertain_action,
    sweep_all_workspaces,
    sweep_workspace_actions,
)
from sourdough.core.action_specs import (
    ActionKindSpec,
    PolicyVerdict,
    UncertainExecutionError,
    clear_action_kinds,
    compute_bound_hash,
    get_action_kind,
    list_action_kinds,
    register_action_kind,
)
from sourdough.core.actor import Actor
from sourdough.core.db import Conn
from sourdough.core.decisions import (
    DecisionProvider,
    build_provider,
    check_unavailable_policies,
    evaluate_with_cache,
)
from sourdough.core.errors import conflict, forbidden, human_only, not_found, policy_blocked
from sourdough.core.workspaces import (
    AuthorityMode,
    get_workspace_state,
    set_workspace_paused,
    update_workspace_authority,
)

__all__ = [
    "ActionKindSpec",
    "AuthorityMode",
    "PolicyVerdict",
    "UncertainExecutionError",
    "approve_action",
    "clear_action_kinds",
    "compute_bound_hash",
    "execute_approved_action",
    "get_action_kind",
    "get_workspace_state",
    "invalidate_by_correlation",
    "list_action_kinds",
    "list_actions",
    "propose_action",
    "register_action_kind",
    "reject_action",
    "resolve_uncertain_action",
    "set_workspace_paused",
    "sweep_all_workspaces",
    "sweep_workspace_actions",
    "undo_action",
    "update_workspace_authority",
]


def _resolve_mode(
    spec: ActionKindSpec, ws: Mapping[str, Any], actor: Actor, override: AuthorityMode | None
) -> AuthorityMode:
    kind_overrides = (ws.get("settings") or {}).get("kind_authority") or {}
    ws_default: AuthorityMode = ws.get("default_authority_mode") or "rule_escalated"
    base: AuthorityMode = kind_overrides.get(spec.kind) or spec.default_authority or ws_default
    mode = (
        base
        if override is None
        else (roles.stricter_authority(base, override) if actor.kind == "agent" else override)
    )
    if actor.kind == "agent":
        role = roles.get_role(actor.agent_role_slug)
        if role is not None and role.authority_floor is not None:
            mode = roles.stricter_authority(mode, role.authority_floor)
    if ws.get("review_everything") and mode in ("auto", "rule_escalated"):
        return "approve"
    return mode


def _run_referee(
    actor: Actor,
    spec: ActionKindSpec,
    canonical: dict[str, Any],
    ws_provider_name: str,
    decision_provider: DecisionProvider | None,
) -> tuple[PolicyVerdict, dict[str, Any]]:
    prov = decision_provider or build_provider(ws_provider_name)
    dec_results = evaluate_with_cache(
        actor.workspace_id,
        actor.user_id,
        spec.decision_input(canonical),
        spec.decision_questions,
        provider=prov,
    )
    trace = {k: v.to_dict() for k, v in dec_results.items()}
    unavail, reason = check_unavailable_policies(spec.decision_questions, dec_results)
    if unavail == "block":
        raise policy_blocked(reason or "Decision referee unavailable", code="decision_unavailable")
    if unavail == "escalate":
        return (
            PolicyVerdict("escalate", reason or "Referee unavailable", "decision_unavailable"),
            trace,
        )
    if spec.decision_router is not None:
        verdict = spec.decision_router(dec_results)
        if verdict.outcome == "block":
            raise policy_blocked(verdict.reason, code=verdict.code)
        return (verdict, trace)
    return (PolicyVerdict("allow", "ok"), trace)


def propose_action(
    actor: Actor,
    kind: str,
    payload: dict[str, Any],
    *,
    title: str | None = None,
    authority_override: AuthorityMode | None = None,
    decision_provider: DecisionProvider | None = None,
) -> dict[str, Any]:
    """Evaluate policy + optional System-1 referee, then auto-execute or queue in `/queue`."""
    if actor.is_guest or actor.member_role == "guest":
        raise forbidden("Guest members have read-only workspace access")
    spec = get_action_kind(kind)
    if actor.kind == "agent" and not roles.action_kind_allowed(actor.agent_role_slug, kind):
        raise forbidden(f"Role '{actor.agent_role_slug}' may not propose action kind '{kind}'")

    canonical = spec.canonical_payload(payload)
    bound_hash = compute_bound_hash(kind, canonical)
    corr_keys = list(dict.fromkeys(spec.correlation_keys(canonical)))
    action_title = (title or kind).strip()[:200]

    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = get_workspace_state(conn, actor.workspace_id)
        if ws["paused"]:
            raise conflict(
                "Workspace is paused; action execution is halted", code="workspace_paused"
            )
        verdict = spec.deterministic_policy(conn, actor, canonical)
        if verdict.outcome == "block":
            raise policy_blocked(verdict.reason, code=verdict.code)
        effective_mode = _resolve_mode(spec, ws, actor, authority_override)
        policy_gen = int(ws["policy_gen"])
        ws_provider = str(ws.get("decision_provider") or "none")

    trace: dict[str, Any] | None = None
    if (
        spec.decision_questions
        and effective_mode == "rule_escalated"
        and verdict.outcome == "allow"
    ):
        verdict, trace = _run_referee(actor, spec, canonical, ws_provider, decision_provider)

    auto_run = (
        effective_mode in ("auto", "rule_escalated")
        and verdict.outcome == "allow"
        and spec.executor is not None
    )
    req_approvals = max(2, spec.required_approvals) if effective_mode == "quorum" else 1

    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        if get_workspace_state(conn, actor.workspace_id)["paused"]:
            raise conflict("Workspace paused during evaluation", code="workspace_paused")
        claim_tok = uuid4() if auto_run else None
        claim_exp = datetime.now(UTC) + timedelta(minutes=5) if auto_run else None
        row = conn.execute(
            """INSERT INTO action_item (
                   workspace_id, kind, status, authority_mode, required_approvals, title,
                   payload, bound_hash, approved_hash, policy_gen, correlation_keys,
                   decision_trace, created_by_kind, created_by_name, owner_user_id,
                   claim_token, claim_expires_at
               ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (
                actor.workspace_id,
                kind,
                "executing" if auto_run else "pending",
                effective_mode,
                req_approvals,
                action_title,
                db.jsonb(canonical),
                bound_hash,
                bound_hash if auto_run else None,
                policy_gen,
                corr_keys,
                db.jsonb(trace) if trace is not None else None,
                actor.kind,
                actor.name,
                actor.user_id,
                claim_tok,
                claim_exp,
            ),
        ).fetchone()
        assert row is not None
        item = dict(row)
        audit.record(
            conn,
            actor,
            authority="policy_auto" if auto_run else "direct",
            event_type="action.auto_started" if auto_run else "action.proposed",
            target_table="action_item",
            target_id=item["id"],
            decision_trace=trace,
            payload={"kind": kind, "bound_hash": bound_hash, "reason": verdict.reason},
        )
        if not auto_run:
            hooks.emit_after_commit(
                "action.proposed", actor, {"action_id": str(item["id"]), "kind": kind}
            )
            return item

    return finish_claimed(actor, spec, item, authority="policy_auto")


def approve_action(
    actor: Actor, action_id: UUID, *, bound_hash: str, note: str | None = None
) -> dict[str, Any]:
    """Human-only approval bound cryptographically to `bound_hash` (supports multi-human quorum)."""
    if not actor.is_human or actor.user_id is None:
        raise human_only("Only a signed-in human member can approve actions")
    if not actor.can_approve:
        raise forbidden("Guest members have read-only access and cannot approve actions")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = get_workspace_state(conn, actor.workspace_id)
        if ws["paused"]:
            raise conflict("Workspace is paused; unpause before approving", code="workspace_paused")
        item = conn.execute(
            "SELECT * FROM action_item WHERE id = %s FOR UPDATE", (action_id,)
        ).fetchone()
        if item is None:
            raise not_found("Action not found")
        if item["status"] != "pending":
            raise conflict(f"Action is '{item['status']}', not 'pending'", code="invalid_state")
        if item["bound_hash"] != bound_hash:
            raise conflict(
                "Action changed since review; reload before approving", code="hash_mismatch"
            )
        if int(item["policy_gen"]) != int(ws["policy_gen"]):
            raise conflict("Workspace policy changed since proposal", code="policy_changed")

        conn.execute(
            """INSERT INTO action_approval (workspace_id, action_id, user_id, approved_hash, decision, note)
               VALUES (%s, %s, %s, %s, 'approve', %s)
               ON CONFLICT (workspace_id, action_id, user_id)
               DO UPDATE SET approved_hash = EXCLUDED.approved_hash, decision = 'approve',
                             note = EXCLUDED.note, decided_at = now()""",
            (actor.workspace_id, action_id, actor.user_id, bound_hash, note),
        )
        cnt = conn.execute(
            """SELECT COUNT(*) AS n FROM action_approval
               WHERE action_id = %s AND decision = 'approve' AND approved_hash = %s""",
            (action_id, bound_hash),
        ).fetchone()
        approvals = int(cnt["n"]) if cnt else 0
        required = int(item["required_approvals"])
        spec = get_action_kind(item["kind"])

        if approvals >= required:
            undo_until = datetime.now(UTC) + timedelta(seconds=max(0, spec.undo_seconds))
            updated = conn.execute(
                """UPDATE action_item
                   SET status = 'approved', approved_hash = %s, undo_until = %s, updated_at = now()
                   WHERE id = %s RETURNING *""",
                (bound_hash, undo_until, action_id),
            ).fetchone()
            assert updated is not None
            audit.record(
                conn,
                actor,
                authority="quorum" if required > 1 else "human",
                event_type="action.approved",
                target_table="action_item",
                target_id=action_id,
                payload={"bound_hash": bound_hash, "approvals": approvals, "required": required},
            )
            return dict(updated)

        audit.record(
            conn,
            actor,
            authority="human",
            event_type="action.quorum_vote",
            target_table="action_item",
            target_id=action_id,
            payload={"bound_hash": bound_hash, "approvals": approvals, "required": required},
        )
        return {**dict(item), "approvals_recorded": approvals}


def reject_action(actor: Actor, action_id: UUID, *, note: str | None = None) -> dict[str, Any]:
    if not actor.is_human or actor.user_id is None:
        raise human_only("Only a signed-in human member can reject actions")
    if not actor.can_approve:
        raise forbidden("Guest members have read-only access and cannot reject actions")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = conn.execute(
            """UPDATE action_item SET status = 'rejected', error_detail = %s, updated_at = now()
               WHERE id = %s AND status IN ('pending', 'approved') RETURNING *""",
            (note, action_id),
        ).fetchone()
        if row is None:
            raise not_found("Open action not found")
        audit.record(
            conn,
            actor,
            authority="human",
            event_type="action.rejected",
            target_table="action_item",
            target_id=action_id,
            payload={"note": note},
        )
        return dict(row)


def undo_action(actor: Actor, action_id: UUID) -> dict[str, Any]:
    if not actor.is_human:
        raise human_only("Only a signed-in human member can undo an approved action")
    if not actor.can_approve:
        raise forbidden("Guest members have read-only access and cannot undo actions")
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        row = conn.execute(
            """UPDATE action_item SET status = 'cancelled', updated_at = now()
               WHERE id = %s AND status = 'approved' AND (undo_until IS NULL OR undo_until > now())
               RETURNING *""",
            (action_id,),
        ).fetchone()
        if row is None:
            raise conflict(
                "Undo window has closed or action is not cancellable", code="undo_closed"
            )
        audit.record(
            conn,
            actor,
            authority="human",
            event_type="action.undone",
            target_table="action_item",
            target_id=action_id,
        )
        return dict(row)


def invalidate_by_correlation(conn: Conn, actor: Actor, keys: Sequence[str]) -> int:
    clean = [k for k in keys if k]
    if not clean:
        return 0
    rows = conn.execute(
        """UPDATE action_item SET status = 'stale', updated_at = now()
           WHERE status IN ('pending', 'approved') AND correlation_keys && %s::text[]
           RETURNING id""",
        (clean,),
    ).fetchall()
    for r in rows:
        audit.record(
            conn,
            actor,
            authority="system",
            event_type="action.invalidated_stale",
            target_table="action_item",
            target_id=r["id"],
            payload={"correlation_keys": clean},
        )
    return len(rows)


def list_actions(conn: Conn, *, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    bounded = max(1, min(limit, 200))
    if status:
        rows = conn.execute(
            "SELECT * FROM action_item WHERE status = %s ORDER BY created_at DESC LIMIT %s",
            (status, bounded),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM action_item ORDER BY created_at DESC LIMIT %s", (bounded,)
        ).fetchall()
    return [dict(r) for r in rows]
