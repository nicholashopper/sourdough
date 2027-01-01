# Pattern: Build an Ordered Review Deck

Use an ordered review deck when humans need to clear high-volume pending actions on a phone in under 30 seconds.

## 1. Query the Highest-Urgency Pending Card

Sort pending actions by an ordinal `ScoreQuestion` stored in `decision_trace`, falling back to FIFO order:

```sql
SELECT *
FROM action_item
WHERE status = 'pending'
ORDER BY
  COALESCE((decision_trace->'urgency'->>'expected')::double precision, 0.0) DESC,
  created_at ASC
LIMIT 1;
```

## 2. Serve One Card at a Time (`GET /deck`)

```python
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sourdough.core import csrf, db
from sourdough.core.actor import Actor

router = APIRouter()

@router.get("/deck", response_class=HTMLResponse)
def review_deck(request: Request, actor: Actor = Depends(require_human_session)) -> HTMLResponse:
    with db.workspace_context(actor.workspace_id, actor.user_id), db.tx() as conn:
        card = conn.execute(
            """SELECT * FROM action_item
               WHERE status = 'pending'
               ORDER BY COALESCE((decision_trace->'urgency'->>'expected')::double precision, 0.0) DESC,
                        created_at ASC
               LIMIT 1"""
        ).fetchone()
        remaining = conn.execute(
            "SELECT COUNT(*) AS n FROM action_item WHERE status = 'pending'"
        ).fetchone()
    return request.app.state.templates.TemplateResponse(
        request,
        "deck.html",
        {
            "actor": actor,
            "card": dict(card) if card else None,
            "remaining": int(remaining["n"]) if remaining else 0,
            "csrf_token": csrf.token_for_request(request),
        },
    )
```

## 3. Keep Hash Binding and Undo Intact

- Post every **Approve** tap straight to `/queue/{action_id}/approve` with both `csrf_token` and the card's exact `bound_hash`. If an agent or teammate edited the action while you read it, Postgres rejects the stale approval with `409 hash_mismatch`.
- Render the Undo bar for `undo_seconds` after each approval so accidental taps cancel cleanly before the sweeper runs the executor.
- Never add blind "Approve all" without displaying exact per-item hashes and keeping an Undo window.
