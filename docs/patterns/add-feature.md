# Pattern: Add a Vertical Feature Slice

Use this procedure to add a new domain capability without violating the four-layer import rules.

## Steps

1. **Optional:** Remove the starter notes slice first with `uv run sd eject-example`.
2. **Create a migration** in `migrations/` numbered `0100+` (for example `0110_meal_plan.sql`).
   - Add `workspace_id uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE` to every table.
   - Use `PRIMARY KEY (workspace_id, id)` and composite `(workspace_id, <fk_id>)` foreign keys.
   - Run `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, `CREATE POLICY`, and `GRANT ... TO sourdough_app`.
3. **Create `src/sourdough/features/<slug>/`** with four files:
   - `repo.py`: Plain SQL queries taking `conn: Conn`.
   - `service.py`: Business logic inside `with db.workspace_context(...), db.tx() as conn:`, `audit.record(...)`, optional `ActionKindSpec`, and `hooks.emit_after_commit(...)`. Reject `guest` humans on write paths (`actor.can_write`).
   - `tools.py`: Register `ToolSpec` bindings via `core.mcp.register_tool`.
   - `routes.py`: Thin FastAPI JSON and HTML routes. Render HTML through `request.app.state.templates`, enforce `core/csrf.py` on HTML POST forms, enforce human sessions on HTML routes, and enforce `roles.tool_allowed()` on REST agent endpoints. Never import `surfaces/`.
4. **Wire the slice** in `src/sourdough/surfaces/app.py`:
   - Call `<slug>.service.register_actions()` and `<slug>.tools.register_tools()` inside `register_all()`.
   - Mount `<slug>.routes.router` inside `create_app()`.
5. **Update `docs/CONTEXT.md`** and add conformance tests in `tests/features/test_<slug>.py`.
6. **Verify:** Run `uv run sd lint`, `uv run pytest`, and `uv run sd eval --all`.

## Rules

- Never import another `features/<other>/` package. Subscribe to post-commit events in `core/hooks.py` instead.
- Never call `db.system_tx()` from a feature slice.
