# AGENTS.md — Sourdough Coding-Agent Constitution

Read `docs/CONTEXT.md` before changing domain behavior. Sourdough is MIT-licensed; keep every edit clean, direct, and self-contained.

## Architecture Laws (Enforced by `uv run sd lint`)

1. **Four one-way layers:** `surfaces/` -> `features/<slug>/` -> `domain/` -> `core/`. Never import upward.
2. **Isolated vertical slices:** `features/<a>/` must never import `features/<b>/`. Emit post-commit events via `core/hooks.py` when one slice reacts to another.
3. **Legibility cap:** Keep every module in `src/sourdough/core/` at or below 450 lines. Split cohesive helpers into dedicated core modules (for example `core/csrf.py`, `core/decision_wire.py`, `core/action_exec.py`, `core/action_specs.py`, `core/workspaces.py`) instead of letting any module sprawl.
4. **No `system_tx()` sprawl:** Only `core/{db,migrate,auth,oauth}.py` may call `db.system_tx()`. All domain and feature queries must run inside `with db.workspace_context(...), db.tx() as conn:`.
5. **Forced RLS & composite FKs:** Every new tenant table must include `workspace_id uuid NOT NULL`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, a `p_<table>` policy using `app_workspace_id()`, grants to `sourdough_app`, and `(workspace_id, id)` composite foreign keys to other tenant tables.

## Authority & Execution Laws

- **Never hold a Postgres transaction open across HTTP calls or executors.** Close `db.tx()` before calling `core/decisions.py` or running an action executor.
- **Preserve the non-negotiable meta-rule:** Non-human actors and `guest` humans must never approve actions, skip the Undo window, weaken authority settings, lower decision thresholds, or unpause a workspace. Never expose an `approve_action` MCP tool.
- **Respect optional setup:** Keep `ROLES = ()` and `DECISION_PROVIDER=none` working cleanly out of the box. Every `Question` must declare `on_unavailable` (`skip` | `escalate` | `block`).
- **Keep HTML forms human-only and CSRF-protected:** Reject Bearer agent tokens on HTML form routes, and require `core/csrf.py` verification on every state-changing HTML POST route.

## UI Craft Standard

- **Use `/impeccable` for all web UI, template, CSS, and visual edits.** Follow the Industrial Kitchen-Lab aesthetic (matte alabaster `#F8F7F4`, pure white `#FFFFFF` panels, carbon ink `#141413`, brushed-steel borders `#DFDDD6`, International Safety Orange `#FF4D00` accents, crisp mono specs, and clear optical hierarchy). Always degrade gracefully if a downstream fork deletes `src/sourdough/surfaces/static/brand/`.

## Adding Features, Ejecting the Starter Slice & Hillclimbing

- Use the recipes in `docs/patterns/` (`add-feature.md`, `add-roles.md`, `decision-gates.md`, `ordered-decks.md`, `channel-stops.md`, `pgvector-search.md`, `oidc-auth.md`, `external-sync.md`).
- When replacing the starter notes slice, run `uv run sd eject-example` (which removes `src/sourdough/features/example_notes/`, `migrations/0100_example_notes.sql`, and `tests/features/test_example_notes.py`, and rewires `surfaces/app.py` cleanly).
- Keep `domain/` and core tests decoupled from any specific feature slice so ejecting or swapping slices never breaks `core/`.
- Never weaken or delete a `non_negotiable` eval case. Follow `src/sourdough/skills/hillclimb/SKILL.md` to raise `core` baselines in `evals/baselines.json`.

## Verification Before Finishing

Tests and evals default to the isolated `sourdough_test` database (`TEST_DATABASE_URL`) so your local `sourdough` development database stays intact. Pure AST lints (`tests/lints/test_layers.py`) run offline without Postgres.

Run all three checks before finishing:

```bash
uv run sd lint
uv run pytest
uv run sd eval --all
```

Run `uv run sd worker` if testing the standalone approved-action sweeper process outside the web server lifespan.
