"""Read-only `/activity` workspace Audit Log surface."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from sourdough.core import actions, audit, csrf, db, workspaces
from sourdough.surfaces import auth_ui

router = APIRouter(tags=["activity"], include_in_schema=False)

_VALID_ACTOR_KINDS = frozenset({"human", "agent", "system"})


@router.get("/activity", response_class=HTMLResponse)
def activity_page(
    request: Request,
    event_type: str = "",
    actor_kind: str = "",
    limit: int = 50,
) -> Response:
    actor = auth_ui.human_actor_for_html(request)
    if actor is None:
        return auth_ui.login_redirect("/activity")

    clean_event = event_type.strip()[:120]
    clean_kind = actor_kind.strip().lower()
    if clean_kind not in _VALID_ACTOR_KINDS:
        clean_kind = ""
    bounded = max(1, min(limit, 200))

    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        ws = workspaces.get_workspace_state(conn, actor.workspace_id)
        pending_count = len(actions.list_actions(conn, status="pending", limit=200))
        events: list[dict[str, Any]]
        if not clean_event and not clean_kind:
            events = [dict(r) for r in audit.list_recent(conn, limit=bounded)]
        else:
            clauses: list[str] = []
            params: list[Any] = []
            if clean_event:
                clauses.append("event_type ILIKE %s")
                params.append(f"{clean_event}%")
            if clean_kind:
                clauses.append("actor_kind = %s")
                params.append(clean_kind)
            params.append(bounded)
            where_sql = " AND ".join(clauses)
            rows = conn.execute(
                f"""SELECT id, actor_kind, actor_name, user_id, authority, event_type,
                           target_table, target_id, request_id, decision_trace, payload, created_at
                    FROM audit_log
                    WHERE {where_sql}
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s""",
                tuple(params),
            ).fetchall()
            events = [dict(r) for r in rows]

    flash_msg, should_clear = auth_ui.pop_flash(request)
    resp = request.app.state.templates.TemplateResponse(
        request,
        "activity.html",
        {
            "actor": actor,
            "workspace": ws,
            "pending_count": pending_count,
            "events": events,
            "event_type": clean_event,
            "actor_kind": clean_kind,
            "limit": bounded,
            "flash": flash_msg,
            "csrf_token": csrf.token_for_request(request),
            "active_nav": "activity",
        },
    )
    return auth_ui.clear_flash_cookie(resp, should_clear)
