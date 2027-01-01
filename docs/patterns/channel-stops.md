# Pattern: Channel Cooldowns and Circuit Stops

Use Postgres-backed cooldowns when an action executor touches an external channel with rate limits or ban risk (email, messaging, social APIs).

## 1. Migration (`migrations/0120_channel_stops.sql`)

```sql
CREATE TABLE channel_stop (
  workspace_id   uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  channel        text NOT NULL,
  stopped_until  timestamptz NOT NULL,
  reason         text NOT NULL,
  updated_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, channel)
);

ALTER TABLE channel_stop ENABLE ROW LEVEL SECURITY;
ALTER TABLE channel_stop FORCE ROW LEVEL SECURITY;
CREATE POLICY p_channel_stop ON channel_stop
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON channel_stop TO sourdough_app;
```

## 2. Enforce in `ActionKindSpec.deterministic_policy`

```python
from sourdough.core.action_specs import PolicyVerdict
from sourdough.core.actor import Actor
from sourdough.core.db import Conn

def check_channel_cooldown(conn: Conn, _actor: Actor, payload: dict[str, object]) -> PolicyVerdict:
    channel = str(payload.get("channel") or "default")
    row = conn.execute(
        """SELECT stopped_until, reason FROM channel_stop
           WHERE channel = %s AND stopped_until > now()""",
        (channel,),
    ).fetchone()
    if row is not None:
        return PolicyVerdict(
            "block",
            f"Channel '{channel}' paused until {row['stopped_until'].isoformat()}: {row['reason']}",
            "channel_cooldown",
        )
    return PolicyVerdict("allow", "ok")
```

## 3. Trip the Breaker Inside the Executor (Outside Any Open `tx()`)

```python
from datetime import UTC, datetime, timedelta
import httpx
from sourdough.core import audit, db
from sourdough.core.action_specs import UncertainExecutionError
from sourdough.core.actor import Actor

def send_via_channel(actor: Actor, payload: dict[str, object]) -> dict[str, object]:
    channel = str(payload["channel"])
    try:
        resp = httpx.post("https://api.example.com/send", json=payload, timeout=10.0)
    except httpx.TimeoutException as exc:
        raise UncertainExecutionError("Remote API timed out; verify delivery manually") from exc

    if resp.status_code == 429:
        until = datetime.now(UTC) + timedelta(hours=24)
        with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
            conn.execute(
                """INSERT INTO channel_stop (workspace_id, channel, stopped_until, reason)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (workspace_id, channel)
                   DO UPDATE SET stopped_until = EXCLUDED.stopped_until,
                                 reason = EXCLUDED.reason, updated_at = now()""",
                (actor.workspace_id, channel, until, "Upstream 429 rate limit"),
            )
            audit.record(conn, actor, authority="system", event_type="channel.stopped",
                         target_table="channel_stop", payload={"channel": channel, "until": until.isoformat()})
        raise RuntimeError(f"Channel '{channel}' hit 429; cooled down for 24h")
    resp.raise_for_status()
    return {"remote_id": resp.json().get("id")}
```

Surface active cooldowns in your UI header with a human-only (`actor.can_approve`) **Clear cooldown** button protected by `core/csrf.py`.
