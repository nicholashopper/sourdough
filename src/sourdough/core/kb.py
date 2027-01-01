"""Shared and private workspace knowledge base backed by Postgres tsvector full-text search."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from sourdough.core import audit
from sourdough.core.actor import Actor
from sourdough.core.db import Conn, jsonb
from sourdough.core.errors import bad_request, forbidden, human_only, not_found

Visibility = Literal["workspace", "private"]

_COLS = (
    "id, workspace_id, owner_user_id, visibility, kind, title, body, tags, meta, "
    "status, confirmed_by, confirmed_at, used_count, created_by, created_at, updated_at"
)


def create_item(
    conn: Conn,
    actor: Actor,
    *,
    title: str,
    body: str,
    kind: str = "fact",
    visibility: Visibility = "workspace",
    tags: list[str] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if (actor.is_human and not actor.can_write) or actor.member_role == "guest":
        raise forbidden("Guest members have read-only access and cannot create KB items")
    clean_title = title.strip()
    if not clean_title:
        raise bad_request("KB item title is required")
    if visibility == "private" and actor.user_id is None:
        raise bad_request("Private KB items require a user_id")
    owner_uid = actor.user_id
    initial_status = "confirmed" if actor.is_human else "draft"
    confirmed_at = datetime.now(UTC) if actor.is_human else None
    row = conn.execute(
        f"""INSERT INTO kb_item (
                workspace_id, owner_user_id, visibility, kind, title, body, tags, meta,
                status, confirmed_by, confirmed_at, created_by
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_COLS}""",
        (
            actor.workspace_id,
            owner_uid,
            visibility,
            kind.strip() or "fact",
            clean_title[:200],
            body.strip(),
            list(tags or []),
            jsonb(meta or {}),
            initial_status,
            actor.user_id if actor.is_human else None,
            confirmed_at,
            actor.name,
        ),
    ).fetchone()
    assert row is not None
    item = dict(row)
    audit.record(
        conn,
        actor,
        authority="direct",
        event_type="kb.created",
        target_table="kb_item",
        target_id=item["id"],
        payload={"visibility": visibility, "kind": item["kind"], "status": initial_status},
    )
    return item


def confirm_item(conn: Conn, actor: Actor, item_id: UUID) -> dict[str, Any]:
    if not actor.is_human:
        raise human_only("Only a human member can confirm KB items")
    if not actor.can_approve:
        raise forbidden("Guest members have read-only access and cannot confirm KB items")
    row = conn.execute(
        f"""UPDATE kb_item
            SET status = 'confirmed', confirmed_by = %s, confirmed_at = now(), updated_at = now()
            WHERE id = %s
            RETURNING {_COLS}""",
        (actor.user_id, item_id),
    ).fetchone()
    if row is None:
        raise not_found("KB item not found")
    item = dict(row)
    audit.record(
        conn,
        actor,
        authority="human",
        event_type="kb.confirmed",
        target_table="kb_item",
        target_id=item_id,
    )
    return item


def search_items(
    conn: Conn,
    query: str,
    *,
    kind: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Full-text ranked search respecting Postgres RLS (`workspace` + caller's `private`)."""
    bounded = max(1, min(limit, 50))
    clean = query.strip()
    if not clean:
        rows = conn.execute(
            f"""SELECT {_COLS}, 1.0 AS score FROM kb_item
                WHERE status != 'dismissed'
                  AND (%s::text IS NULL OR kind = %s)
                ORDER BY (status = 'confirmed') DESC, updated_at DESC
                LIMIT %s""",
            (kind, kind, bounded),
        ).fetchall()
        return [dict(r) for r in rows]

    rows = conn.execute(
        f"""SELECT {_COLS},
                   ts_rank_cd(search_tsv, plainto_tsquery('english', %s))
                     * CASE WHEN status = 'confirmed' THEN 1.25 ELSE 1.0 END AS score
            FROM kb_item
            WHERE status != 'dismissed'
              AND (%s::text IS NULL OR kind = %s)
              AND (
                search_tsv @@ plainto_tsquery('english', %s)
                OR title ILIKE %s
                OR body ILIKE %s
              )
            ORDER BY score DESC, updated_at DESC
            LIMIT %s""",
        (clean, kind, kind, clean, f"%{clean}%", f"%{clean}%", bounded),
    ).fetchall()
    return [dict(r) for r in rows]
