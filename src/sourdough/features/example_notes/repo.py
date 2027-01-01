"""Plain SQL queries for the flavorless `example_notes` reference slice."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sourdough.core.db import Conn


def list_notes(conn: Conn, *, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT id, workspace_id, title, body, tags, pinned,
                  created_by_kind, created_by_name, created_at, updated_at
           FROM workspace_note
           ORDER BY pinned DESC, updated_at DESC
           LIMIT %s""",
        (max(1, min(limit, 200)),),
    ).fetchall()
    return [dict(r) for r in rows]


def get_note(conn: Conn, note_id: UUID) -> dict[str, Any] | None:
    row = conn.execute(
        """SELECT id, workspace_id, title, body, tags, pinned,
                  created_by_kind, created_by_name, created_at, updated_at
           FROM workspace_note WHERE id = %s""",
        (note_id,),
    ).fetchone()
    return dict(row) if row else None


def note_exists(conn: Conn, note_id: UUID) -> bool:
    row = conn.execute("SELECT 1 FROM workspace_note WHERE id = %s", (note_id,)).fetchone()
    return row is not None


def insert_note(
    conn: Conn,
    *,
    workspace_id: UUID,
    title: str,
    body: str,
    tags: list[str],
    pinned: bool,
    created_by_kind: str,
    created_by_name: str,
) -> dict[str, Any]:
    row = conn.execute(
        """INSERT INTO workspace_note
               (workspace_id, title, body, tags, pinned, created_by_kind, created_by_name)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           RETURNING id, workspace_id, title, body, tags, pinned,
                     created_by_kind, created_by_name, created_at, updated_at""",
        (workspace_id, title, body, tags, pinned, created_by_kind, created_by_name),
    ).fetchone()
    assert row is not None
    return dict(row)


def update_note(
    conn: Conn,
    note_id: UUID,
    *,
    title: str | None = None,
    body: str | None = None,
    tags: list[str] | None = None,
    pinned: bool | None = None,
) -> dict[str, Any] | None:
    existing = get_note(conn, note_id)
    if existing is None:
        return None
    row = conn.execute(
        """UPDATE workspace_note
           SET title = %s, body = %s, tags = %s, pinned = %s, updated_at = now()
           WHERE id = %s
           RETURNING id, workspace_id, title, body, tags, pinned,
                     created_by_kind, created_by_name, created_at, updated_at""",
        (
            title if title is not None else existing["title"],
            body if body is not None else existing["body"],
            tags if tags is not None else existing["tags"],
            pinned if pinned is not None else existing["pinned"],
            note_id,
        ),
    ).fetchone()
    return dict(row) if row else None


def delete_note(conn: Conn, note_id: UUID) -> bool:
    row = conn.execute(
        "DELETE FROM workspace_note WHERE id = %s RETURNING id", (note_id,)
    ).fetchone()
    return row is not None


def insert_dispatch(
    conn: Conn,
    *,
    workspace_id: UUID,
    note_id: UUID,
    recipient: str,
    summary: str,
    dispatched_by: str,
) -> dict[str, Any]:
    row = conn.execute(
        """INSERT INTO note_dispatch (workspace_id, note_id, recipient, summary, dispatched_by)
           VALUES (%s, %s, %s, %s, %s)
           RETURNING id, workspace_id, note_id, recipient, summary, dispatched_by, dispatched_at""",
        (workspace_id, note_id, recipient, summary, dispatched_by),
    ).fetchone()
    assert row is not None
    return dict(row)


def list_dispatches(conn: Conn, *, limit: int = 30) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT d.id, d.note_id, n.title AS note_title, d.recipient,
                  d.summary, d.dispatched_by, d.dispatched_at
           FROM note_dispatch d
           JOIN workspace_note n
             ON n.workspace_id = d.workspace_id AND n.id = d.note_id
           ORDER BY d.dispatched_at DESC
           LIMIT %s""",
        (max(1, min(limit, 100)),),
    ).fetchall()
    return [dict(r) for r in rows]
