# Pattern: Add an External Sync Worker

Run external polling or webhook ingestion as plain Python functions that write state through the same RLS context as humans and agents.

## 1. Idempotent Sync Table (`migrations/0130_external_sync.sql`)

```sql
CREATE TABLE external_item (
  id           uuid NOT NULL DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  source       text NOT NULL,
  external_id  text NOT NULL,
  thread_key   text NOT NULL,
  body         text NOT NULL,
  synced_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, id),
  UNIQUE (workspace_id, source, external_id)
);

ALTER TABLE external_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE external_item FORCE ROW LEVEL SECURITY;
CREATE POLICY p_external_item ON external_item
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON external_item TO sourdough_app;
```

## 2. Fetch Outside `tx()`, Upsert & Invalidate Inside One Short `tx()`

```python
from uuid import UUID
import httpx
from sourdough.core import actions, audit, db
from sourdough.core.actor import Actor

def sync_workspace_feed(workspace_id: UUID, *, feed_url: str) -> int:
    # Step 1: Fetch remote data strictly outside any Postgres transaction.
    resp = httpx.get(feed_url, timeout=15.0)
    resp.raise_for_status()
    records: list[dict[str, str]] = resp.json()["items"]
    if not records:
        return 0

    # Step 2: Upsert idempotently and invalidate stale pending actions in one short tx().
    worker = Actor.system(workspace_id=workspace_id, name="sync-worker")
    changed_keys: list[str] = []
    with db.workspace_context(workspace_id), db.tx() as conn:
        for rec in records:
            conn.execute(
                """INSERT INTO external_item (workspace_id, source, external_id, thread_key, body)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (workspace_id, source, external_id)
                   DO UPDATE SET body = EXCLUDED.body, synced_at = now()""",
                (workspace_id, "feed", rec["id"], rec["thread_key"], rec["body"]),
            )
            changed_keys.append(f"thread:{rec['thread_key']}")
        actions.invalidate_by_correlation(conn, worker, changed_keys)
        audit.record(
            conn, worker, authority="system", event_type="sync.completed",
            target_table="external_item", payload={"count": len(records)},
        )
    return len(records)
```

## 3. Schedule Without Heavy Brokers

- Use `FOR UPDATE SKIP LOCKED` with a short `claim_expires_at` lease when multiple worker replicas claim jobs from Postgres (matching `core/action_exec.py`).
- Invoke your sync command from cron, systemd, or a lightweight container sidecar alongside `uv run sd worker`.
