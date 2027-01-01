"""Append-only workspace audit log with request correlation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Literal
from uuid import UUID

from sourdough.core.actor import Actor
from sourdough.core.db import Conn, jsonb

AuthorityLabel = Literal["direct", "policy_auto", "human", "quorum", "system"]

_request_id: ContextVar[str | None] = ContextVar("sourdough_request_id", default=None)


@contextmanager
def request_correlation(request_id: str | None) -> Iterator[None]:
    tok = _request_id.set(request_id)
    try:
        yield
    finally:
        _request_id.reset(tok)


def current_request_id() -> str | None:
    return _request_id.get()


def record(
    conn: Conn,
    actor: Actor,
    *,
    authority: AuthorityLabel,
    event_type: str,
    target_table: str | None = None,
    target_id: UUID | None = None,
    decision_trace: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> int:
    """Append one immutable audit entry inside the caller's transaction."""
    row = conn.execute(
        """INSERT INTO audit_log (
               workspace_id, actor_kind, actor_name, user_id, authority,
               event_type, target_table, target_id, request_id, decision_trace, payload
           )
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           RETURNING id""",
        (
            actor.workspace_id,
            actor.kind,
            actor.name,
            actor.user_id,
            authority,
            event_type,
            target_table,
            target_id,
            actor.request_id or current_request_id(),
            jsonb(decision_trace) if decision_trace is not None else None,
            jsonb(payload or {}),
        ),
    ).fetchone()
    assert row is not None
    return int(row["id"])


def list_recent(conn: Conn, *, limit: int = 50) -> list[dict[str, Any]]:
    bounded = max(1, min(limit, 200))
    return list(
        conn.execute(
            """SELECT id, actor_kind, actor_name, user_id, authority, event_type,
                      target_table, target_id, request_id, decision_trace, payload, created_at
               FROM audit_log
               ORDER BY created_at DESC, id DESC
               LIMIT %s""",
            (bounded,),
        ).fetchall()
    )
